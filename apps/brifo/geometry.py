"""WGS84 geometry checks, reusing the existing measurement service (no GIS server)."""
import math
import hashlib
import json
from django.core.exceptions import ValidationError
from apps.geo_operations.services.geometry import validate_geojson_geometry, _distance_m


def cross(a, b, c):
    return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])


def on_segment(p, a, b):
    return abs(cross(a, b, p)) < 1e-13 and min(a[0], b[0])-1e-12 <= p[0] <= max(a[0], b[0])+1e-12 and min(a[1], b[1])-1e-12 <= p[1] <= max(a[1], b[1])+1e-12


def intersects(a, b, c, d, proper=False):
    values = cross(a,b,c), cross(a,b,d), cross(c,d,a), cross(c,d,b)
    if values[0]*values[1] < -1e-26 and values[2]*values[3] < -1e-26:
        return True
    return False if proper else any([on_segment(c,a,b), on_segment(d,a,b), on_segment(a,c,d), on_segment(b,c,d)])


def inside(p, ring, boundary=True):
    hit = False
    for a,b in zip(ring, ring[1:]):
        if on_segment(p,a,b):
            return boundary
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < (b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0]:
            hit = not hit
    return hit


def overlaps(g1, g2):
    a,b = g1['coordinates'][0], g2['coordinates'][0]
    if any(intersects(p,q,r,s,proper=True) for p,q in zip(a,a[1:]) for r,s in zip(b,b[1:])):
        return True
    for ring, other in [(a,b),(b,a)]:
        samples = ring[:-1] + [[(p[0]+q[0])/2,(p[1]+q[1])/2] for p,q in zip(ring,ring[1:])]
        if any(inside(p,other,False) for p in samples): return True
    # Coincident polygons have no strictly interior vertices.
    return all(any(on_segment(p,r,s) for r,s in zip(b,b[1:])) for p in a[:-1])


def validate_geometry(g, allowed=None):
    if g is None: return None
    if not isinstance(g,dict): raise ValidationError('Usa una geometría GeoJSON WGS84.')
    if allowed and g.get('type') not in allowed: raise ValidationError('Tipo de geometría incompatible.')
    if g.get('type') == 'MultiLineString':
        lines=g.get('coordinates')
        if not isinstance(lines,list) or not lines: raise ValidationError('MultiLineString vacío.')
        if sum(len(x) for x in lines) > 1500: raise ValidationError('Máximo 1500 vértices.')
        summaries=[validate_geometry({'type':'LineString','coordinates':x}) for x in lines]
        return {'length_m':sum(x['length_m'] for x in summaries),'area_m2':0}
    summary=validate_geojson_geometry(g)
    if summary.vertex_count > 1500: raise ValidationError('Máximo 1500 vértices.')
    if g['type']=='LineString' and summary.length_m == 0: raise ValidationError('El camino debe tener longitud.')
    if g['type']=='Polygon':
        if len(g['coordinates']) != 1: raise ValidationError('No se admiten huecos; importa polígonos simples.')
        ring=g['coordinates'][0]
        if summary.area_m2 < .1: raise ValidationError('Polígono sin superficie.')
        segments=list(zip(ring,ring[1:]))
        for i,(a,b) in enumerate(segments):
            if a==b: raise ValidationError('Vértices consecutivos repetidos.')
            for j,(c,d) in enumerate(segments):
                if j<=i+1 or (i==0 and j==len(segments)-1): continue
                if intersects(a,b,c,d): raise ValidationError('El polígono se cruza a sí mismo.')
    return {'length_m':summary.length_m,'area_m2':summary.area_m2,'perimeter_m':summary.perimeter_m}


def distance_to_segment(p,a,b):
    scale=111195
    cos=math.cos(math.radians(p[1]))
    ax,ay=(a[0]-p[0])*scale*cos,(a[1]-p[1])*scale
    bx,by=(b[0]-p[0])*scale*cos,(b[1]-p[1])*scale
    dx,dy=bx-ax,by-ay
    t=max(0,min(1,-(ax*dx+ay*dy)/(dx*dx+dy*dy))) if dx or dy else 0
    return math.hypot(ax+t*dx,ay+t*dy)


def legacy_polygon(raw):
    """Normalize only the coordinate representations already supported by the parcel map."""
    try:
        value=json.loads(raw) if isinstance(raw,str) else raw
        if isinstance(value,dict) and value.get('type')=='Polygon': return value['coordinates'][0]
        if isinstance(value,dict): value=value.get('points',value.get('coordinates',[]))
        while value and isinstance(value[0], (list, tuple)) and value[0] and isinstance(value[0][0], (list, tuple)):
            value = value[0]
        ring=[]
        for p in value:
            if isinstance(p,dict): ring.append([float(p.get('lng',p.get('lon',p.get('longitude')))),float(p.get('lat',p.get('latitude')))])
            else:ring.append([float(p[1]),float(p[0])])
        if ring[0]!=ring[-1]:ring.append(ring[0])
        return ring if len(ring)>=4 else None
    except (ValueError,TypeError,IndexError,KeyError):return None


def validate_road_route(g, roads, blocked=(), parcel_rings=()):
    segments=[]
    for road in roads:
        if road.geo_asset_id and (road.geo_asset.is_deleted or not road.geo_asset.is_active or road.geo_asset.operational_status!='ACTIVE'): continue
        if road.road_geometry_hash != geometry_hash(road.effective_geometry): continue
        geom=road.effective_geometry
        if not geom: continue
        lines=geom['coordinates'] if geom['type']=='MultiLineString' else [geom['coordinates']]
        for line in lines: segments.extend(zip(line,line[1:]))
    if not segments: raise ValidationError('Primero valida explícitamente una red de caminos habilitados.')
    closed_segments=[]
    closed_polygons=[]
    for geom in blocked:
        if not geom:continue
        if geom['type']=='Polygon':closed_polygons.append(geom['coordinates'][0])
        if geom['type'] in ['LineString','MultiLineString']:
            lines=geom['coordinates'] if geom['type']=='MultiLineString' else [geom['coordinates']]
            for line in lines:closed_segments.extend(zip(line,line[1:]))
    bounds=lambda ring:(min(p[0] for p in ring),min(p[1] for p in ring),max(p[0] for p in ring),max(p[1] for p in ring))
    route_bounds=bounds(g['coordinates'])
    parcel_areas=[]
    for ring in list(parcel_rings)+closed_polygons:
        if not ring:continue
        box=bounds(ring)
        if box[0]<=route_bounds[2] and box[2]>=route_bounds[0] and box[1]<=route_bounds[3] and box[3]>=route_bounds[1]:parcel_areas.append((box,ring))
    if validate_geometry(g)['length_m'] > 100000: raise ValidationError('Recorrido demasiado extenso (máximo 100 km).')
    for a,b in zip(g['coordinates'],g['coordinates'][1:]):
        steps=max(1, math.ceil(_distance_m(a,b)/5))
        for n in range(steps+1):
            p=[a[0]+(b[0]-a[0])*n/steps,a[1]+(b[1]-a[1])*n/steps]
            if min(distance_to_segment(p,c,d) for c,d in segments)>5:
                raise ValidationError('El recorrido sale de la red vial validada (tolerancia 5 m).')
            if any(distance_to_segment(p,c,d)<5 for c,d in closed_segments):
                raise ValidationError('El recorrido cruza un tramo bloqueado o restringido.')
            if any(box[0]<=p[0]<=box[2] and box[1]<=p[1]<=box[3] and inside(p,ring,False) for box,ring in parcel_areas):
                raise ValidationError('El recorrido cruza una parcela o zona cerrada; revisa el trazado.')


def geometry_hash(g):
    return hashlib.sha256(json.dumps(g,sort_keys=True).encode()).hexdigest()
