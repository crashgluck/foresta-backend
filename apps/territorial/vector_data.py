"""Bounded vector documents shared by uploads and map editing."""
import gzip
import hashlib
import json
import math
import re
import uuid

from django.core.exceptions import ValidationError as GeometryError
from rest_framework import serializers

from apps.geo_operations.services.geometry import validate_geojson_geometry, validate_position
from .terrain import artifact_path

MAP_TYPES = ['other', 'buildings', 'forest', 'scrub', 'grass', 'trees', 'water', 'roads']
BUILDING_TYPES = ['building', 'house', 'warehouse', 'facility', 'other']


def feature_identifier(feature, index):
    identifier = str(feature.get('id') if feature.get('id') is not None else index)
    if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,180}', identifier) or identifier in ('.', '..'):
        identifier = 'id-' + hashlib.sha256(identifier.encode()).hexdigest()[:32]
    return identifier


def clean_properties(value):
    if not isinstance(value, dict):
        raise serializers.ValidationError('Propiedades inválidas.')
    result = {'name': str(value.get('name', value.get('title', 'Elemento')))[:180]}
    for key in ('source', 'source_id', 'class', 'subtype'):
        if key in value and isinstance(value[key], (str, int, float)):
            result[key] = str(value[key])[:250]
    for key, choices in [('mapType', MAP_TYPES), ('buildingCategory', BUILDING_TYPES)]:
        if key in value:
            if value[key] not in choices:
                raise serializers.ValidationError('Categoría inválida.')
            result[key] = value[key]
    if value.get('color') is not None:
        if not isinstance(value['color'], str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', value['color']):
            raise serializers.ValidationError('El color debe tener formato #RRGGBB.')
        result['color'] = value['color']
    if value.get('height_m') is not None:
        height = value['height_m']
        if isinstance(height, bool) or not isinstance(height, (int, float)) or not math.isfinite(height) or not 0.5 <= height <= 200:
            raise serializers.ValidationError('Altura entre 0,5 y 200 m.')
        result['height_m'] = height
    return result


def clean_collection(document, *, allow_empty=False):
    if not isinstance(document, dict) or document.get('type') != 'FeatureCollection' or not isinstance(document.get('features'), list):
        raise serializers.ValidationError('Se requiere un FeatureCollection GeoJSON WGS84.')
    if document.get('crs') or len(document['features']) > 5000:
        raise serializers.ValidationError('Máximo 5000 elementos en WGS84.')
    clean, ids = [], set()
    bbox, vertices = [180., 90., -180., -90.], 0
    for index, feature in enumerate(document['features']):
        if not isinstance(feature, dict) or feature.get('type') != 'Feature':
            raise serializers.ValidationError('Elemento inválido.')
        geometry = feature.get('geometry')
        try:
            summary = validate_geojson_geometry(geometry)
            count = summary.vertex_count
            if geometry['type'] == 'Polygon':
                count = 0
                for ring in geometry['coordinates']:
                    if len(ring) < 4 or ring[0] != ring[-1]:
                        raise GeometryError('Anillo sin cerrar.')
                    for point in ring:
                        validate_position(point)
                    count += len(ring)
            if count > 5000:
                raise GeometryError('Demasiados vértices.')
        except (GeometryError, TypeError, KeyError, ValueError) as exc:
            raise serializers.ValidationError('Geometría inválida. Usa puntos, líneas o polígonos WGS84 de hasta 5000 vértices.') from exc
        vertices += count
        if vertices > 50000:
            raise serializers.ValidationError('Máximo 50.000 vértices por capa.')
        west, south, east, north = summary.bbox
        bbox = [min(bbox[0], west), min(bbox[1], south), max(bbox[2], east), max(bbox[3], north)]
        identifier = feature_identifier(feature, index)
        if not identifier or len(identifier) > 180 or identifier in ids:
            raise serializers.ValidationError('Los identificadores deben ser únicos.')
        ids.add(identifier)
        clean.append({'type': 'Feature', 'id': identifier, 'geometry': geometry,
                      'properties': clean_properties(feature.get('properties') or {})})
    if not clean and not allow_empty:
        raise serializers.ValidationError('La capa está vacía.')
    output = {'type': 'FeatureCollection', 'features': clean}
    try:
        size = len(json.dumps(output, allow_nan=False).encode())
    except (TypeError, ValueError) as exc:
        raise serializers.ValidationError('La capa contiene coordenadas o valores no válidos.') from exc
    if size > 5_000_000:
        raise serializers.ValidationError('Máximo 5 MB por capa.')
    return output, bbox if clean else [], vertices


def read_vector(row):
    try:
        with gzip.open(artifact_path(row.artifact), 'rt', encoding='utf-8') as handle:
            document = json.load(handle)
    except (OSError, ValueError) as exc:
        from rest_framework.exceptions import NotFound
        raise NotFound('Falta el archivo de la capa. Vuelve a importar el GeoJSON original.') from exc
    # Older imports had no feature IDs. The original index remains stable.
    for index, feature in enumerate(document['features']):
        feature['id'] = feature_identifier(feature, index)
    return document


def vector_document(row, document=None):
    document = document if document is not None else read_vector(row)
    return {**document, 'revision': row.metadata.get('vector_revision', 0), 'layer': {
        'id': str(row.pk), 'name': row.name,
        'map_type': row.metadata.get('map_type'),
        'color': row.metadata.get('color'),
        'color_configured': 'color' in row.metadata,
        'building_category': row.metadata.get('building_category'),
    }}


def write_revision(row, document):
    from .processing import save_json
    clean, bbox, vertices = clean_collection(document, allow_empty=True)
    digest = hashlib.sha256(json.dumps(clean, sort_keys=True).encode()).hexdigest()
    if row.checksum == digest and row.artifact and artifact_path(row.artifact).is_file():
        return row.artifact, digest, bbox, vertices, clean
    relative = f'datasets/{row.pk}/vectors/{uuid.uuid4()}.json.gz'
    save_json(relative, clean)
    return relative, digest, bbox, vertices, clean
