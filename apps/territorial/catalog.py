"""Read adapters. No owner, resident, contact or financial fields leave these adapters."""
from django.db.models import Max

from apps.brifo.geometry import legacy_polygon
from apps.brifo.models import Element, Sector, Incident, ParcelAssessment
from apps.geo_operations.models import GeoAsset
from apps.maps_app.models import ParcelMapGeometry
from apps.operations.models import OperationTask
from .conf import DEFAULT_BBOX


LAYERS = [
    ('parcels', 'Parcelas', 'Comunidad', '#c6e9b7', 'ParcelMapGeometry', None),
    ('roads', 'Caminos', 'Cartografía', '#efc47b', 'GeoAsset / BRIFO', None),
    ('sectors', 'Sectores', 'Comunidad', '#aebaf4', 'BRIFO Sector', None),
    ('infrastructure', 'Infraestructura', 'Seguridad', '#59c9e5', 'GeoAsset', None),
    ('resources', 'Recursos y agua', 'Emergencias', '#5baceb', 'BRIFO Element', None),
    ('incidents', 'Incidentes reales', 'Incendios', '#f07563', 'BRIFO Incident', None),
    ('tasks', 'Obras y mantenimiento', 'Comunidad', '#eab881', 'OperationTask', None),
]


def feature(identifier, geometry, properties):
    return {'type': 'Feature', 'id': identifier, 'geometry': geometry, 'properties': properties}


def geometries(layer, search=''):
    from .worker_db import refresh_worker_connections
    refresh_worker_connections()
    if layer == 'parcels':
        assessments = dict(ParcelAssessment.objects.values_list('parcela_id', 'habitability'))
        qs = ParcelMapGeometry.objects.select_related('parcela').filter(parcela__is_deleted=False)
        if search:
            qs = qs.filter(parcela__codigo_parcela__icontains=search)
        for row in qs.iterator(chunk_size=250):
            ring = legacy_polygon(row.coordinates)
            if ring:
                yield feature(f'parcel-{row.pk}', {'type': 'Polygon', 'coordinates': [ring]}, {
                    'name': row.parcela.codigo_parcela, 'record_id': row.parcela_id, 'record_type': 'parcel',
                    'sector': row.parcela.letra_lote, 'status': row.parcela.estado,
                    'habitability': assessments.get(row.parcela_id, 'Desconocida'),
                    'source': row.source_label or 'Cartografía existente', 'updated_at': row.updated_at.isoformat(),
                })
    elif layer in ['roads', 'infrastructure']:
        qs = GeoAsset.objects.filter(is_active=True).select_related('category')
        qs = qs.filter(category__service_type='ROADS') if layer == 'roads' else qs.exclude(category__service_type='ROADS')
        for row in qs.iterator():
            yield feature(f'asset-{row.pk}', row.geometry, {
                'name': row.title, 'record_id': row.pk, 'record_type': 'asset', 'status': row.operational_status,
                'category': row.category.name, 'color': row.category.color, 'source': 'Inventario georreferenciado',
                'updated_at': row.updated_at.isoformat(),
            })
        if layer == 'roads':
            for row in Element.objects.filter(kind='ROAD', geo_asset__isnull=True, incident__isnull=True).iterator():
                if row.geometry:
                    yield feature(f'brifo-{row.pk}', row.geometry, {
                        'name': row.name, 'record_id': row.pk, 'record_type': 'brifo', 'status': row.status,
                        'validation': row.validation, 'classification': row.properties.get('classification', ''),
                        'source': 'BRIFO', 'updated_at': row.updated_at.isoformat(),
                    })
    elif layer == 'sectors':
        for row in Sector.objects.all():
            if row.geometry:
                yield feature(f'sector-{row.pk}', row.geometry, {'name': row.name, 'code': row.code,
                    'record_id': row.pk, 'record_type': 'sector', 'validation': row.validation, 'updated_at': row.updated_at.isoformat()})
    elif layer == 'resources':
        for row in Element.objects.filter(kind__in=['RESOURCE', 'WATER', 'WATCH'], incident__isnull=True):
            if row.effective_geometry:
                yield feature(f'brifo-{row.pk}', row.effective_geometry, {'name': row.name, 'kind': row.kind,
                    'record_id': row.pk, 'record_type': 'brifo', 'status': row.status, 'validation': row.validation,
                    'position_source': row.position_source, 'reported_at': row.reported_at.isoformat() if row.reported_at else None})
    elif layer == 'incidents':
        for row in Incident.objects.filter(simulation=False).exclude(geometry=None):
            yield feature(f'incident-{row.pk}', row.geometry, {'name': row.name, 'status': row.status,
                'record_id': row.pk, 'record_type': 'incident', 'date': row.detected_at.isoformat()})
    elif layer == 'tasks':
        for row in OperationTask.objects.exclude(geometry=None).exclude(geometry={}):
            yield feature(f'task-{row.pk}', row.geometry, {'name': row.title, 'status': row.status,
                'record_id': row.pk, 'record_type': 'task', 'updated_at': row.updated_at.isoformat()})


def collection(layer, search=''):
    return {'type': 'FeatureCollection', 'features': list(geometries(layer, search))}


def layer_catalog():
    # Catalog counts and extents are computed once by the cached manifest endpoint.
    output = []
    for key, name, group, color, source, resolution in LAYERS:
        data = list(geometries(key))
        output.append({'id': key, 'name': name, 'group': group, 'color': color, 'source': source,
            'count': len(data), 'resolution_m': resolution, 'description': 'Registros originales de la comunidad.',
            'updated_at': max((f['properties'].get('updated_at', '') for f in data), default=None),
            'limitations': 'Inventario administrativo; verificar precisión y estado en terreno.',
            'legend': [{'label': name, 'color': color}]})
    return output
