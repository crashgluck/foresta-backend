"""Prepare native VALPO cells and a stitched half-resolution overview offline."""
import math
import sqlite3
import re
import numpy as np
import shapely
from shapely.geometry import box, shape
from shapely.ops import transform, unary_union
from prepare_forest_tiles import write_resource

CELLS = 64


def footprint(database, forward, parcel_shape):
    with sqlite3.connect(database.resolve().as_uri()+'?mode=ro', uri=True) as db:
        rows = db.execute('SELECT p.codigo_parcela,g.coordinates FROM parcels_parcel p JOIN '
                          'maps_app_parcelmapgeometry g ON g.parcela_id=p.id WHERE p.is_deleted=0 AND g.is_deleted=0')
        parcels = [(code, transform(forward, parcel_shape(raw))) for code, raw in rows]
        sites = db.execute('select a.id, a.title, c.name, a.center_lng,a.center_lat from geo_operations_geoasset a '
                           'join geo_operations_geoassetcategory c on c.id=a.category_id '
                           'where a.is_active and not a.is_deleted and not c.is_deleted').fetchall()
    labels = []
    for pk, name, category, lng, lat in sites:
        if lng is None or lat is None:
            continue
        # Do not export arbitrary free text from operational records.
        if re.fullmatch(r'Club house [12]', name, re.I) and category == 'Areas verdes':
            title = name.title()
        elif category in ('Portones', 'Instalaciones') and re.fullmatch(r'Portal (Norte|Sur|Mestiza|GHR|Q|I)', name):
            title = name
        elif category == 'Grifos contra incendios':
            title = 'Grifo'
        else:
            continue
        labels.append((pk, title, *forward(lng, lat)))
    return parcels, labels


def native_grid(dataset, parcels):
    extent = shapely.total_bounds([g for _, g in parcels])
    step = dataset.res[0]
    if step != dataset.res[1] or dataset.transform.b or dataset.transform.d:
        raise ValueError('Se requiere una grilla norte arriba con celdas cuadradas.')
    # Include geographic context on either side, aligned to original pixel centres.
    span = max(extent[2]-extent[0], extent[3]-extent[1])
    cells = (math.ceil(span/(CELLS*step))+1)*CELLS
    row, col = dataset.index((extent[0]+extent[2])/2, (extent[1]+extent[3])/2)
    east, north = dataset.xy(row, col)
    data = dataset.read(1, masked=True).astype(float).filled(np.nan)
    h0 = round(data[row,col]/10)*10
    half = cells//2
    if min(row,col)<half or row+half>=dataset.height or col+half>=dataset.width:
        raise ValueError('El margen supera la fuente DEM. Revisar la extensión antes de exportar.')
    heights = data[row-half:row+half+1,col-half:col+half+1]-h0
    return [float(east),float(north),h0], dict(width=cells+1,height=cells+1,step=step,west=-half*step,
        north=-half*step,values=[round(v,3) if math.isfinite(v) else None for v in heights.flat],nodata=None)


def blocks(output, grid, origin, parcels, labels, coverage, polygons, trees, sample):
    valid = unary_union([g for _,g in parcels if g.is_valid])
    result = dict(source='ParcelMapGeometry',mapped_m2=round(valid.area,2),
        uncovered_m2=round(valid.difference(coverage).area,2),invalid=[code for code,g in parcels if not g.is_valid],
        missing=[code for code,g in parcels if not coverage.covers(g)],sites=[],trees=[],blocks=[])
    def point(e,n):
        x,z=round(e-origin[0],3),round(origin[1]-n,3)
        y=sample(grid,x,z)
        return [x,round(y,3),z] if y is not None else None
    for pk,title,e,n in labels:
        if anchor:=point(e,n):
            result['sites'].append(dict(id=pk,title=title,point=anchor))
    for fid,tree in trees:
        if anchor:=point(tree.x,tree.y):
            result['trees'].append(dict(id=fid,point=anchor))
    woods=unary_union(polygons['forest']).buffer(-3)
    avoid=unary_union(polygons['excluded']).buffer(3)
    shapely.prepare(woods)
    shapely.prepare(avoid)
    step=grid['step']
    width=grid['width']
    heights=np.array(grid['values'],dtype=float).reshape(width,width)
    for r in range(0,width-1,CELLS):
        for c in range(0,width-1,CELLS):
            x,z=grid['west']+c*step,grid['north']+r*step
            size=step*CELLS
            a=heights[r:r+CELLS+1,c:c+CELLS+1]
            if not np.isfinite(a).any():
                continue
            # Full perimeter and first inner row support a triangle fan at each coarse edge.
            edge = [float(v) if np.isfinite(v) else None for strip in (a[:2],a[-2:],a[:,:2],a[:,-2:]) for v in strip.flat]
            rng=np.random.default_rng([49271,r,c])
            xs,zs=rng.uniform(0,size,(2,1600))
            xs+=x
            zs+=z
            e,n=origin[0]+xs,origin[1]-zs
            mask=shapely.contains_xy(woods,e,n) & ~shapely.intersects_xy(avoid,e,n)
            decor=[p for i in np.flatnonzero(mask) if (p:=point(e[i],n[i]))][:500]
            full=[float(v) if np.isfinite(v) else None for v in a.flat]
            tile=write_resource(output,'sector',dict(values=full,decor=decor))
            result['blocks'].append(dict(**tile,x=x,z=z,size=size,cells=CELLS,edge=edge,
                bounds=[x,float(np.nanmin(a)),z,x+size,float(np.nanmax(a))+30,z+size],
                voids=np.flatnonzero(~np.isfinite(a)).tolist()))
    overview=dict(grid,width=(width+1)//2,height=(width+1)//2,step=2*step,
                  values=[float(v) if np.isfinite(v) else None for v in heights[::2,::2].flat])
    overview['blocks']=result.pop('blocks')
    return overview,result
