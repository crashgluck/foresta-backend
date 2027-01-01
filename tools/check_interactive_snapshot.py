"""Check the prepared package against the source DB and GIS files without accessing people."""
import gzip
import hashlib
import json
import sqlite3

from prepare_interactive_forest import BACKEND, WORKSPACE, encoded, sample_grid, source_features, FORWARD
from prepare_interactive_associations import fingerprint, parcel_shape
from shapely.geometry import shape
from shapely.ops import transform


def check():
    root = BACKEND / 'apps/territorial/data/interactive'
    manifest = json.loads((root / 'manifest.json').read_bytes())
    index = json.loads((root / 'associations.json').read_bytes())
    assert index['scene_revision'] == manifest['revision']

    def load(entry):
        data = (root / entry['file']).read_bytes()
        assert hashlib.sha256(data).hexdigest() == entry['sha256']
        return json.loads(gzip.decompress(data))

    terrain = load(manifest['terrain'])
    origin = manifest['transform']['origin_utm_m']
    if 'community' in manifest:
        import rasterio
        import numpy as np
        from community_blocks import native_grid, footprint, CELLS
        from shapely.ops import unary_union
        from shapely.geometry import Point
        parcels, sites = footprint(BACKEND/'db.sqlite3',FORWARD.transform,parcel_shape)
        with rasterio.open(WORKSPACE/'VALPO-QGIS/Foresta-VALPO-12_5m.tif') as dataset:
            reference, full=native_grid(dataset,parcels)
        assert origin==reference
        values=np.array(full['values']).reshape(full['width'],full['width'])
        assert terrain['values']==values[::2,::2].flatten().tolist()
        assert len(terrain['blocks'])==((full['width']-1)//CELLS)**2
        assert len({(t['x'],t['z']) for t in terrain['blocks']})==len(terrain['blocks'])
        assert not manifest['community']['missing']
        assert all(g.bounds[0]>=origin[0]+full['west'] and g.bounds[2]<=origin[0]-full['west']
                   and g.bounds[1]>=origin[1]+full['north'] and g.bounds[3]<=origin[1]-full['north'] for _,g in parcels)
        places=[]
        for block in terrain['blocks']:
            data=load(block)
            col=int((block['x']-full['west'])/full['step'])
            row=int((block['z']-full['north'])/full['step'])
            a=values[row:row+CELLS+1,col:col+CELLS+1]
            assert a.flatten().tolist()==data['values']
            assert block['edge']==[v for strip in (a[:2],a[-2:],a[:,:2],a[:,-2:]) for v in strip.flat]
            for x,y,z in data['decor']:
                assert abs(sample_grid(full,x,z)-y)<.001
                places.append(Point(origin[0]+x,origin[1]-z))
        def polygons(prefix):
            return [transform(FORWARD.transform,shape(f['geometry'])) for f in
                    source_features(next((WORKSPACE/'qgis/foresta-capas').glob(prefix+'*.geojson')))]
        import shapely
        woods=unary_union(polygons('03-'))
        exclusion=unary_union(polygons('01-')+polygons('06-')+polygons('08-')+
                               [g.buffer(2.5) for g in polygons('02-')])
        shapely.prepare(woods)
        shapely.prepare(exclusion)
        assert shapely.contains(woods,places).all() and not shapely.intersects(exclusion,places).any()
        print('Validated blocks, mapped area and decorative vegetation:',len(terrain['blocks']),manifest['community']['mapped_m2'],len(places))
        terrain=full
    with sqlite3.connect((BACKEND / 'db.sqlite3').as_uri() + '?mode=ro', uri=True) as db:
        rows = db.execute('SELECT p.id,p.codigo_parcela,g.coordinates FROM parcels_parcel p '
                          'JOIN maps_app_parcelmapgeometry g ON g.parcela_id=p.id '
                          'WHERE p.is_deleted=0 AND g.is_deleted=0')
        parcels = {pk: (code, raw) for pk, code, raw in rows}
    sources = {}
    for layer, filename in [('buildings','01-edificaciones2.geojson'),('roads','02-caminos2.geojson')]:
        for row in source_features(WORKSPACE / 'qgis/foresta-capas' / filename):
            fid = f"{layer}:{row['properties']['source_id']}:{hashlib.sha256(encoded(row['geometry'])).hexdigest()[:12]}"
            sources[fid] = row['geometry']
    for layer in manifest['layers']:
        max_error = 0
        features = load(layer)['features']
        for f in features:
            p = f['properties']
            assert set(p) <= {'name','kind','source','parcel_id','source_id','latitude','longitude','clipped',
                              'classification','vegetation_type','height_estimated','height_m','base_method',
                              'display_width_m','width_estimated'}
            if layer['id'] == 'parcels':
                pk = p['parcel_id']
                code, raw = parcels[pk]
                assert f['id'] == f'parcel:{pk}' and code == p['name']
                assert fingerprint(raw) == index['parcels'][str(pk)]['geometry_hash']
                reference = parcel_shape(raw)
            elif layer['id'] != 'vegetation':
                reference = shape(sources[f['id']])
                if layer['id'] == 'buildings':
                    assert f['id'] in index['buildings'] and p['height_estimated'] and p['height_m'] > 0
            if layer['id'] != 'vegetation':
                from shapely.geometry import Point
                point = Point(*FORWARD.transform(p['longitude'], p['latitude']))
                distance = transform(FORWARD.transform, reference).distance(point)
                assert distance <= p.get('display_width_m', 0) / 2 + .41, (f['id'], distance)
            geom = f['geometry']
            polygons = [geom['coordinates']] if geom['type']=='Polygon' else geom['coordinates']
            for polygon in polygons:
                for ring in polygon:
                    for x,y,z in ring:
                        max_error = max(max_error, abs(y - sample_grid(terrain,x,z)))
            coords = f.get('surface_positions', [])
            for i in range(0,len(coords),3):
                x,y,z = coords[i:i+3]
                max_error = max(max_error, abs(y - sample_grid(terrain,x,z)))
        assert max_error < .005
        print(layer['id'], len(features), 'max vertical error (m)',round(max_error,6))
        if layer['id']=='buildings' and 'community' in manifest:
            assert len({f['code'] for f in features})==len(features)
        if layer['id']=='vegetation' and 'cover' in manifest:
            def triangles(items):
                for item in items:
                    a = item['surface_positions']
                    for i in range(0,len(a),9):
                        yield item['id'],tuple(a[i:i+9])
            from collections import Counter
            tiled = [f for tile in manifest['cover']['tiles'] for f in load(tile)['features']]
            assert Counter(triangles(features)) == Counter(triangles(tiled))
            assert len(load(manifest['cover'])['mask']) == (terrain['width']-1)*(terrain['height']-1)


if __name__ == '__main__':
    check()
