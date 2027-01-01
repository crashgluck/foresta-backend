"""Build a private, non-personal GIS association index offline. Never served as a resource."""
import argparse
import gzip
import hashlib
import json
import sqlite3
from pathlib import Path
from shapely.geometry import shape, Polygon
from shapely.ops import transform
from prepare_interactive_forest import FORWARD, encoded, source_features, BACKEND, WORKSPACE


def fingerprint(value):
    if isinstance(value, str):
        value = json.loads(value)
    return hashlib.sha256(encoded(value)).hexdigest()


def parcel_shape(value):
    if isinstance(value, str):
        value = json.loads(value)
    if isinstance(value, dict) and value.get('type') in ('Polygon', 'MultiPolygon'):
        return shape(value)
    while isinstance(value, list) and value and isinstance(value[0], list) and value[0] and isinstance(value[0][0], list):
        value = value[0]
    return Polygon([(p.get('lng', p.get('lon')), p['lat']) if isinstance(p, dict) else (p[1], p[0]) for p in value])


def proposals(building, parcels):
    candidates = []
    covered = []
    for parcel_id, polygon in parcels.items():
        if not polygon.intersects(building):
            continue
        intersection = building.intersection(polygon)
        if intersection.area <= 0.01:
            continue
        covered.append(intersection)
        candidates.append({'parcel_id': parcel_id, 'intersection_m2': round(intersection.area, 2),
                           'building_fraction': round(intersection.area / building.area, 6)})
    from shapely.ops import unary_union
    outside = 1 - unary_union(covered).area / building.area if covered else 1
    return {'candidates': sorted(candidates, key=lambda c: -c['intersection_m2']),
            'outside_fraction': round(max(0, outside), 6),
            'flags': [name for name, condition in [('multiple_parcels', len(candidates) > 1),
                      ('outside_parcels', outside > 0.01), ('no_match', not candidates)] if condition],
            'method': 'intersection_full_geometry_epsg32719', 'review_status': 'pending',
            'source': '01-edificaciones2.geojson + maps_app_parcelmapgeometry'}


def build(database, source_dir, output):
    manifest = json.loads((output / 'manifest.json').read_text(encoding='utf-8'))
    layer = next(l for l in manifest['layers'] if l['id'] == 'buildings')
    with gzip.open(output / layer['file'], 'rt', encoding='utf-8') as f:
        scene_ids = {feature['id'] for feature in json.load(f)['features']}
    parcels, records, invalid = {}, {}, []
    connection = sqlite3.connect(f'file:{database.resolve().as_posix()}?mode=ro', uri=True)
    rows = connection.execute('SELECT p.id, g.coordinates FROM parcels_parcel p JOIN maps_app_parcelmapgeometry g ON g.parcela_id=p.id WHERE p.is_deleted=0 AND g.is_deleted=0')
    for parcel_id, raw in rows:
        try:
            polygon = transform(FORWARD.transform, parcel_shape(raw))
            if polygon.is_empty or not polygon.is_valid:
                invalid.append(parcel_id)
                continue
            parcels[parcel_id] = polygon
            records[str(parcel_id)] = {'geometry_hash': fingerprint(raw), 'area_m2_estimated': round(polygon.area, 2)}
        except (ValueError, TypeError, KeyError):
            invalid.append(parcel_id)
    connection.close()
    buildings = {}
    for feature in source_features(source_dir / '01-edificaciones2.geojson'):
        source_id = feature['properties']['source_id']
        feature_id = f"buildings:{source_id}:{hashlib.sha256(encoded(feature['geometry'])).hexdigest()[:12]}"
        if feature_id not in scene_ids:
            continue
        polygon = transform(FORWARD.transform, shape(feature['geometry']))
        if not polygon.is_valid or polygon.is_empty or polygon.area <= 0:
            buildings[feature_id] = {'candidates': [], 'method': 'unavailable', 'review_status': 'pending', 'flags': ['invalid_geometry']}
            continue
        buildings[feature_id] = dict(proposals(polygon, parcels), source_id=source_id)
    result = {'schema_version': 1, 'scene_revision': manifest['revision'], 'parcels': records,
              'buildings': buildings, 'invalid_parcel_ids': invalid,
              'notes': 'No ownership or personal data. Spatial candidates never confirm an association.'}
    (output / 'associations.json').write_bytes(encoded(result))
    return {'parcels': len(records), 'buildings': len(buildings), 'invalid_parcels': len(invalid)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=BACKEND / 'db.sqlite3')
    parser.add_argument('--source-dir', type=Path, default=WORKSPACE / 'qgis' / 'foresta-capas')
    parser.add_argument('--output', type=Path, default=BACKEND / 'apps' / 'territorial' / 'data' / 'interactive')
    args = parser.parse_args()
    print(json.dumps(build(args.database, args.source_dir, args.output)))
