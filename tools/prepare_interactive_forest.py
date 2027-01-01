"""Offline, read-only GIS export. Run with requirements-geospatial.txt, never from HTTP."""
import argparse
import collections
import gzip
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import struct

import numpy as np
from pyproj import Transformer
import rasterio
from rasterio.features import shapes
from rasterio.transform import Affine
from shapely.geometry import Polygon, box, mapping, shape
from shapely.ops import transform, unary_union
from shapely import constrained_delaunay_triangles
from shapely.strtree import STRtree

BACKEND = Path(__file__).resolve().parents[1]
WORKSPACE = BACKEND.parent
FORWARD = Transformer.from_crs(4326, 32719, always_xy=True)
INVERSE = Transformer.from_crs(32719, 4326, always_xy=True)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf8')


def assess_glb(path):
    with path.open('rb') as stream:
        magic, version, length = struct.unpack('<III', stream.read(12))
        size, kind = struct.unpack('<II', stream.read(8))
        document = json.loads(stream.read(size))
    if magic != 0x46546C67 or version != 2 or kind != 0x4E4F534A:
        raise ValueError('GLB no reconocido')
    return {
        'file': path.name, 'bytes': length, 'sha256': digest(path),
        'meshes': len(document['meshes']),
        'triangles': sum(document['accessors'][p['indices']]['count'] // 3
                         for mesh in document['meshes'] for p in mesh['primitives']),
        'georeference': document.get('extras', {}).get('georeference'),
        'estimated_building_height_m': document.get('extras', {}).get('building_display_height_m'),
        'used': False,
        'reason': 'Mallas agrupadas sin identidad individual de edificio; se regeneran objetos desde vectores con source_id.',
    }


def sample_raster(dataset, east, north):
    """Bilinear interpolation at pixel centres; missing neighbours remain NoData."""
    col, row = (~dataset.transform) * (east, north)
    col, row = col - .5, row - .5
    x, y = math.floor(col), math.floor(row)
    values = dataset.read(1, window=rasterio.windows.Window(x, y, 2, 2), boundless=True, masked=True)
    if values.shape != (2, 2) or np.ma.getmaskarray(values).any() or not np.isfinite(values).all():
        return None
    fx, fy = col - x, row - y
    return float((values[0, 0] * (1 - fx) + values[0, 1] * fx) * (1 - fy)
                 + (values[1, 0] * (1 - fx) + values[1, 1] * fx) * fy)


def prepare_terrain(dataset, origin, half_extent, step):
    count = round(2 * half_extent / step) + 1
    values = []
    for row in range(count):
        for col in range(count):
            value = sample_raster(dataset, origin[0] - half_extent + col * step,
                                  origin[1] + half_extent - row * step)
            values.append(round(value - origin[2], 3) if value is not None else None)
    return {'width': count, 'height': count, 'step': step, 'west': -half_extent,
            'north': -half_extent, 'values': values, 'nodata': None}


def sample_grid(grid, x, z):
    col, row = (x - grid['west']) / grid['step'], (z - grid['north']) / grid['step']
    if not 0 <= col <= grid['width'] - 1 or not 0 <= row <= grid['height'] - 1:
        return None
    ix, iy = min(math.floor(col), grid['width'] - 2), min(math.floor(row), grid['height'] - 2)
    fx, fy = col - ix, row - iy
    a, b, c, d = [grid['values'][r * grid['width'] + q]
                   for r, q in [(iy, ix), (iy, ix + 1), (iy + 1, ix), (iy + 1, ix + 1)]]
    if any(v is None for v in (a, b, c, d)):
        return None
    return (a + (b - a) * fx + (c - a) * fy) if fx + fy <= 1 else (d + (c - d) * (1 - fx) + (b - d) * (1 - fy))


def terrain_coverage(grid, origin):
    array = np.array([np.nan if v is None else v for v in grid['values']]).reshape(grid['height'], grid['width'])
    valid = np.isfinite(array)
    cells = (valid[:-1, :-1] & valid[1:, :-1] & valid[:-1, 1:] & valid[1:, 1:]).astype('uint8')
    affine = Affine(grid['step'], 0, origin[0] + grid['west'], 0, -grid['step'], origin[1] - grid['north'])
    return unary_union([shape(g) for g, value in shapes(cells, mask=cells.astype(bool), transform=affine) if value])


def polygon_parts(geometry):
    if geometry.geom_type == 'Polygon':
        yield geometry
    elif geometry.geom_type in ('MultiPolygon', 'GeometryCollection'):
        for part in geometry.geoms:
            yield from polygon_parts(part)


def terrain_triangles(grid, origin):
    triangles, heights = [], []
    for row in range(grid['height'] - 1):
        for col in range(grid['width'] - 1):
            corners = [(row, col), (row, col + 1), (row + 1, col), (row + 1, col + 1)]
            values = [grid['values'][r * grid['width'] + c] for r, c in corners]
            if any(v is None for v in values):
                continue
            for indexes in [(0, 2, 1), (1, 2, 3)]:
                points = [(origin[0] + grid['west'] + corners[i][1] * grid['step'],
                           origin[1] - grid['north'] - corners[i][0] * grid['step']) for i in indexes]
                triangles.append(Polygon(points))
                heights.append([values[i] for i in indexes])
    return triangles, heights


def surface_mesh(geometry, origin, triangles, heights, tree):
    """Clip to exact DEM triangles offline: no intersecting overlay/terrain planes."""
    positions = []
    for index in tree.query(geometry, predicate='intersects'):
        ground = triangles[index]
        intersection = geometry.intersection(ground)
        if intersection.area < .0001:
            continue
        a, b, c = list(ground.exterior.coords)[:3]
        ha, hb, hc = heights[index]
        denominator = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        for part in polygon_parts(intersection):
            for triangle in constrained_delaunay_triangles(part).geoms:
                for east, north in list(triangle.exterior.coords)[:3]:
                    wa = ((b[1] - c[1]) * (east - c[0]) + (c[0] - b[0]) * (north - c[1])) / denominator
                    wb = ((c[1] - a[1]) * (east - c[0]) + (a[0] - c[0]) * (north - c[1])) / denominator
                    height = wa * ha + wb * hb + (1 - wa - wb) * hc
                    positions.extend([round(east - origin[0], 3), round(height, 3), round(origin[1] - north, 3)])
    return positions


def local_geometry(geometry, origin, terrain):
    """Preserve Polygon holes and MultiPolygon parts; never flatten nested rings."""
    polygons = []
    for part in polygon_parts(geometry):
        rings = []
        for ring in [part.exterior, *part.interiors]:
            output = []
            for east, north, *_ in ring.coords:
                x, z = round(east - origin[0], 3), round(origin[1] - north, 3)
                # Quantization may exceed the edge by < 0.5 mm.
                x = max(terrain['west'], min(-terrain['west'], x))
                z = max(terrain['north'], min(-terrain['north'], z))
                h = sample_grid(terrain, x, z)
                if h is None:
                    return None
                output.append([x, round(h, 3), z])
            rings.append(output)
        polygons.append(rings)
    if not polygons:
        return None
    return {'type': 'Polygon' if len(polygons) == 1 else 'MultiPolygon',
            'coordinates': polygons[0] if len(polygons) == 1 else polygons}


def source_features(path):
    document = json.loads(path.read_text(encoding='utf8'))
    crs = document.get('crs', {}).get('properties', {}).get('name', 'EPSG:4326')
    if crs not in ('EPSG:4326', 'urn:ogc:def:crs:OGC:1.3:CRS84', 'urn:ogc:def:crs:EPSG::4326'):
        raise ValueError(f'CRS inesperado en {path.name}: {crs}')
    return document['features']


def build(args):
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    from community_blocks import blocks, footprint, native_grid
    from prepare_interactive_associations import parcel_shape
    parcels, sites = footprint(args.database, FORWARD.transform, parcel_shape)
    polygons = {'forest': [], 'excluded': []}
    community = not args.prototype
    east, north = FORWARD.transform(args.longitude, args.latitude)
    with rasterio.open(args.dem) as dataset:
        if dataset.crs.to_epsg() != 32719 or dataset.crs.linear_units != 'metre':
            raise ValueError('Se requiere DEM EPSG:32719 con unidades métricas.')
        if community:
            origin, terrain = native_grid(dataset, parcels)
            args.size, args.step = -2*terrain['west'],terrain['step']
            args.longitude, args.latitude = INVERSE.transform(*origin[:2])
        else:
            center_height = sample_raster(dataset, east, north)
            if center_height is None:
                raise ValueError('El origen no tiene elevación válida.')
            origin = [round(east, 3), round(north, 3), round(center_height / 10) * 10.]
            terrain = prepare_terrain(dataset, origin, args.size / 2, args.step)
        raster_info = {'bounds':list(dataset.bounds), 'nodata':dataset.nodata, ** {'file': args.dem.name, 'crs': str(dataset.crs), 'units': 'metres',
                       'pixel_size_m': list(dataset.res), 'sha256': digest(args.dem),
                       'vertical_datum': dataset.tags().get('VERTICAL_DATUM', 'Not declared in source files')}}
    half = args.size / 2
    aoi = box(origin[0] - half, origin[1] - half, origin[0] + half, origin[1] + half)
    coverage = terrain_coverage(terrain, origin).intersection(aoi)
    if not community:
        ground_triangles, ground_heights = terrain_triangles(terrain, origin)
        ground_index = STRtree(ground_triangles)
    skipped = collections.Counter()
    features = {'parcels': [], 'roads': [], 'buildings': [], 'vegetation': []}
    sources = []
    trees = []
    if community:
        for filename in ['04-arbole2s.geojson','06-piscinas.geojson','08-cuerpos-de-agua.geojson']:
            path = args.vectors / filename
            sources.append({'file':filename,'sha256':digest(path),'crs':'EPSG:4326','units':'degrees'})
            for f in source_features(path):
                geom = transform(FORWARD.transform, shape(f['geometry']))
                if filename.startswith('04'):
                    trees.append((f['properties']['source_id'],geom))
                else:
                    polygons['excluded'].append(geom)

    def add(layer, identifier, geometry, properties):
        if not geometry.is_valid:
            skipped[f'{layer}_invalid'] += 1
            return
        if not geometry.intersects(aoi):
            return
        clipped = geometry.intersection(coverage)
        if community:
            if layer in ('buildings','roads'):
                polygons['excluded'].append(clipped)
            elif properties.get('vegetation_type') == 'Bosque':
                polygons['forest'].append(clipped)
        if not community or layer in ('roads','vegetation'):
            clipped = clipped.simplify(.4, preserve_topology=True)
        if clipped.is_empty:
            skipped[f'{layer}_outside_terrain'] += 1
            return
        local = local_geometry(clipped, origin, terrain)
        if local is None:
            skipped[f'{layer}_nodata_or_nonpolygon'] += 1
            return
        centre = clipped.representative_point()
        lon, lat = INVERSE.transform(centre.x, centre.y)
        item = {'id': identifier, 'geometry': local, 'properties': {
            **properties, 'longitude': round(lon, 8), 'latitude': round(lat, 8),
            'clipped': not aoi.covers(geometry),
        }}
        if community:
            item['point'] = [round(centre.x-origin[0],3),0,round(origin[1]-centre.y,3)]
            item['point'][1] = round(sample_grid(terrain,item['point'][0],item['point'][2]),3)
            minx,miny,maxx,maxy = clipped.bounds
            item['bounds'] = [round(minx-origin[0],3),round(origin[1]-maxy,3),round(maxx-origin[0],3),round(origin[1]-miny,3)]
            if layer == 'buildings':
                item['code'] = 'ED-' + hashlib.sha256(identifier.encode()).hexdigest()[:8].upper()
        elif layer != 'buildings':
            item['surface_positions'] = surface_mesh(clipped, origin, ground_triangles, ground_heights, ground_index)
        features[layer].append(item)

    # Read-only SQLite snapshot; no Django startup, migrations, writes or personal fields.
    connection = sqlite3.connect(args.database.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        rows = connection.execute('SELECT p.id,p.codigo_parcela,g.coordinates,g.source_label FROM parcels_parcel p '
                                  'JOIN maps_app_parcelmapgeometry g ON g.parcela_id=p.id '
                                  'WHERE p.is_deleted=0 AND g.is_deleted=0 ORDER BY p.id').fetchall()
        parcel_source = []
        for identifier, code, raw, source in rows:
            try:
                value = json.loads(raw) if isinstance(raw, str) else raw
                if isinstance(value, dict) and value.get('type') in ('Polygon', 'MultiPolygon'):
                    geometry = shape(value)
                else:
                    while isinstance(value, list) and value and isinstance(value[0], list) and isinstance(value[0][0], list):
                        value = value[0]
                    geometry = Polygon([(p.get('lng', p.get('lon')), p['lat']) if isinstance(p, dict)
                                        else (p[1], p[0]) for p in value])
                parcel_source.append([identifier, code, mapping(geometry)])
                add('parcels', f'parcel:{identifier}', transform(FORWARD.transform, geometry), {
                    'name': code, 'parcel_id': identifier, 'source': source or 'ParcelMapGeometry', 'kind': 'parcels'})
            except (TypeError, ValueError, KeyError, IndexError):
                skipped['parcels_unreadable'] += 1
    finally:
        connection.close()
    sources.append({'file': 'ParcelMapGeometry / Parcel (SQLite read-only)', 'crs': 'EPSG:4326',
                    'units': 'degrees', 'sha256': hashlib.sha256(encoded(parcel_source)).hexdigest(),
                    'fields': ['parcel_id', 'codigo_parcela', 'coordinates', 'source_label']})
    for filename, layer in [('01-edificaciones2.geojson', 'buildings'), ('02-caminos2.geojson', 'roads'),
                            ('03-bosques2.geojson', 'vegetation'), ('05-vegetacion.geojson', 'vegetation')]:
        path = args.vectors / filename
        sources.append({'file': filename, 'crs': 'EPSG:4326', 'units': 'degrees', 'sha256': digest(path)})
        for source in source_features(path):
            p = source['properties']
            if not p.get('source_id'):
                raise ValueError(f'Falta source_id en {filename}')
            geometry = transform(FORWARD.transform, shape(source['geometry']))
            properties = {'name': p.get('name', layer), 'source': p.get('source', 'Overture Maps'),
                          'source_id': p['source_id'], 'kind': layer, 'classification': p.get('class', p.get('subtype', '')),
                          'vegetation_type': p.get('tipo_vegetacion', '')}
            if layer == 'roads':
                width = {'residential': 5, 'living_street': 4, 'track': 3, 'footway': 1.5, 'path': 1.5}.get(p.get('class'), 4)
                geometry = geometry.buffer(width / 2, cap_style='flat', join_style='round', quad_segs=2)
                properties.update({'display_width_m': width, 'width_estimated': True})
            if layer == 'buildings':
                properties.update({'height_m': args.building_height, 'height_estimated': True,
                                   'base_method': 'maximum footprint boundary elevation'})
            # Split export fragments keep source ID, plus a hash of the original geometry.
            suffix = hashlib.sha256(encoded(source['geometry'])).hexdigest()[:12]
            add(layer, f'{layer}:{p["source_id"]}:{suffix}', geometry, properties)
    for layer in features:
        features[layer].sort(key=lambda f: f['id'])
        ids = [f['id'] for f in features[layer]]
        if len(ids) != len(set(ids)):
            raise ValueError(f'Identificadores duplicados en {layer}')

    controls = []
    used = set()
    original_parcels = {f'parcel:{row[0]}': shape(row[2]) for row in parcel_source}
    for index, target in enumerate([(-half * .65, -half * .6), (half * .6, -half * .2), (-half * .15, half * .65)]):
        candidates = [(math.hypot(v[0] - target[0], v[2] - target[1]), f, v)
                      for f in features['parcels'] if f['id'] not in used
                      for ring in ([f['geometry']['coordinates'][0]] if f['geometry']['type'] == 'Polygon'
                                   else [part[0] for part in f['geometry']['coordinates']]) for v in ring[:-1]]
        if not candidates:
            break
        _, feature, local = min(candidates, key=lambda x: x[0])
        used.add(feature['id'])
        original = original_parcels[feature['id']]
        reference_vertices = [v for p in polygon_parts(original) for v in p.exterior.coords[:-1]]
        lon, lat = min(reference_vertices, key=lambda v: math.hypot(
            FORWARD.transform(*v)[0] - origin[0] - local[0], FORWARD.transform(*v)[1] - origin[1] + local[2]))
        e, n = FORWARD.transform(lon, lat)
        horizontal_error = math.hypot(e - origin[0] - local[0], n - origin[1] + local[2])
        if horizontal_error > .01:
            raise ValueError('Punto de control no corresponde a un vértice original (<1 cm).')
        roundlon, roundlat = INVERSE.transform(e, n)
        controls.append({'id': f'P{index + 1}', 'name': f'Vertice de parcela {feature["properties"]["name"]}',
                         'feature_id': feature['id'], 'local': local, 'geographic': [lon, lat],
                         'source_alignment_error_m': horizontal_error,
                         'roundtrip_error_degrees': max(abs(roundlon - lon), abs(roundlat - lat))})

    def resource(name, document):
        raw = encoded(document)
        token = hashlib.sha256(raw).hexdigest()[:12]
        filename = f'{name}-{token}.json.gz'
        compressed = gzip.compress(raw, mtime=0)
        target = output / filename
        if not target.exists() or target.read_bytes() != compressed:
            temporary = output / (filename + '.pending')
            temporary.write_bytes(compressed)
            temporary.replace(target)
        return {'file': filename, 'bytes': len(compressed), 'decoded_bytes': len(raw),
                'sha256': hashlib.sha256(compressed).hexdigest()}

    lon1, lat1 = INVERSE.transform(origin[0] - half, origin[1] - half)
    lon2, lat2 = INVERSE.transform(origin[0] + half, origin[1] + half)
    if community:
        preview, extent = blocks(output,terrain,origin,parcels,sites,coverage,polygons,trees,sample_grid)
    manifest = {
        'schema_version': 1, 'name': 'Comunidad Foresta' if community else 'Foresta central · sector N y entorno', 'size_m': args.size,
        'transform': {'source_crs': 'EPSG:4326', 'local_crs': 'EPSG:32719', 'origin_utm_m': origin,
                      'origin_lon_lat': [args.longitude, args.latitude], 'scale': 1,
                      'axes': {'x': 'east', 'y': 'up', 'z': 'south'}, 'vertical_exaggeration': 1},
        'bbox_wgs84': [lon1, lat1, lon2, lat2], 'terrain_source': raster_info, 'sources': sources,
        'terrain': resource('terrain', preview if community else terrain), 'layers': [], 'controls': controls,
        'glb_assessment': assess_glb(args.glb), 'skipped': dict(skipped),
        'default_building_height_m': args.building_height,
        'limitations': ['Alturas de edificios y anchos de caminos estimados; no son mediciones.',
                        'Datum vertical VALPO no declarado. Escala 1:1, sin exageración vertical.',
                        'Vegetación representada por superficies cartografiadas; no se inventan árboles individuales.',
                        'Vínculos edificio–parcela no inferidos. Geometrías administrativas sin precisión catastral garantizada.',
                        'Snapshot preparado fuera de HTTP; regenerar para incorporar cambios administrativos.'],
        'attribution': 'Overture Maps contributors and source providers; relieve VALPO.rar / 5.jp2; parcelas de la comunidad.',
        'license_status': 'Conservar atribuciones y verificar derechos de redistribución del DEM VALPO; datum y licencia no declarados en origen.',
    }
    for key, label in [('parcels', 'Parcelas'), ('roads', 'Caminos'), ('buildings', 'Edificaciones'), ('vegetation', 'Vegetación')]:
        manifest['layers'].append({'id': key, 'name': label, 'count': len(features[key]),
                                   **resource(key, {'features': features[key]})})
    if community:
        manifest['community'] = extent
        manifest['limitations'][2]='Copas decorativas separadas de los árboles individuales de Overture.'
    manifest['revision'] = hashlib.sha256(encoded(manifest)).hexdigest()[:16]
    from prepare_forest_tiles import prepare
    if not community:
        prepare(output, manifest)
    # Manifest last: existing readers keep immutable previous resource filenames.
    staging = output / 'manifest.pending'
    staging.write_bytes(encoded(manifest))
    staging.replace(output / 'manifest.json')
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=BACKEND / 'db.sqlite3')
    parser.add_argument('--dem', type=Path, default=WORKSPACE / 'VALPO-QGIS/Foresta-VALPO-12_5m.tif')
    parser.add_argument('--vectors', type=Path, default=WORKSPACE / 'qgis/foresta-capas')
    parser.add_argument('--glb', type=Path, default=WORKSPACE / 'qgis/Foresta-visualizacion-3D.glb')
    parser.add_argument('--output', type=Path, default=BACKEND / 'apps/territorial/data/interactive')
    parser.add_argument('--longitude', type=float, default=-71.282)
    parser.add_argument('--latitude', type=float, default=-32.536)
    parser.add_argument('--size', type=float, default=1600)
    parser.add_argument('--step', type=float, default=12.5)
    parser.add_argument('--building-height', type=float, default=3.2)
    parser.add_argument('--prototype', action='store_true', help='Usar recorte manual en vez de toda la comunidad.')
    args = parser.parse_args()
    if not all(math.isfinite(v) for v in [args.longitude, args.latitude, args.size, args.step, args.building_height]):
        parser.error('Los parámetros deben ser finitos.')
    if not 100 <= args.size <= 4000 or not 5 <= args.step <= 50 or args.size % args.step or not .5 <= args.building_height <= 30:
        parser.error('Tamaño 100–4000 m divisible por paso 5–50 m; altura 0,5–30 m.')
    manifest = build(args)
    print(json.dumps({'revision': manifest['revision'], 'layers': [(x['id'], x['count'], x['bytes']) for x in manifest['layers']],
                      'terrain_bytes': manifest['terrain']['bytes'], 'skipped': manifest['skipped'],
                      'controls': manifest['controls']}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
