"""Live authorized business records; GIS intersections are prepared offline only."""
import hashlib
import json
from django.utils import timezone

from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import has_role_at_least
from apps.parcels.models import Parcel
from apps.people.models import ParcelOwnership
from apps.maps_app.models import ParcelMapGeometry
from apps.geo_operations.models import GeoAsset
from apps.accounts.models import UserActorType
from .interactive_views import scene_root


class InteractiveBusinessPermission(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_active
                    and has_role_at_least(user, 'CONSULTA')
                    and user.actor_type not in (UserActorType.PORTAL_ACCESO, UserActorType.OPERADOR_DRONE))


def private_index():
    try:
        root = scene_root()
        index = json.loads((root / 'associations.json').read_text(encoding='utf-8'))
        manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
        return index if index.get('scene_revision') == manifest['revision'] else {}
    except (OSError, ValueError, KeyError):
        return {}


def current_geometry(parcel_id, index):
    record = index.get('parcels', {}).get(str(parcel_id))
    geometry = ParcelMapGeometry.objects.filter(parcela_id=parcel_id).first()
    if not record or not geometry:
        return False
    value = geometry.coordinates
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return False
    digest = hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
    return digest == record.get('geometry_hash')


def parcel_summary(parcel):
    return {'id': parcel.pk, 'code': parcel.codigo_parcela, 'status': parcel.estado}


def asset_summary(asset):
    return {'id': asset.pk, 'title': asset.title, 'code': asset.code,
            'operational_status': asset.operational_status,
            'parcel_id': asset.parcela_id, 'category': asset.category.name if asset.category else None}


def ownership_state(ownership):
    today = timezone.localdate()
    if not ownership.is_active:
        return 'historical'
    if ownership.fecha_inicio and ownership.fecha_inicio > today:
        return 'future'
    if ownership.fecha_fin and ownership.fecha_fin < today:
        return 'historical'
    return 'current'


def building_record(feature_id, index):
    prepared = index.get('buildings', {}).get(feature_id)
    bindings = list(GeoAsset.objects.filter(properties__interactive_feature_id=feature_id)
                    .select_related('category', 'parcela'))
    if prepared is None and not bindings:
        return None
    # Explicit asset links have authority; a geometry never establishes ownership.
    explicit = [asset for asset in bindings if asset.parcela_id and not asset.parcela.is_deleted]
    unique = len(bindings) == 1 and len(explicit) == 1
    candidates = []
    for candidate in (prepared or {}).get('candidates', []):
        parcel = Parcel.objects.filter(pk=candidate['parcel_id']).first()
        if parcel and current_geometry(parcel.pk, index):
            candidates.append(dict(candidate, parcel=parcel_summary(parcel)))
    return {'id': feature_id, 'source_id': (prepared or {}).get('source_id'),
            'assets': [asset_summary(asset) for asset in bindings],
            'parcel': parcel_summary(explicit[0].parcela) if unique else None,
            'association': {'method': 'explicit_geoasset_parcela' if unique else (prepared or {}).get('method', 'unavailable'),
                            'source': 'GeoAsset.parcela' if unique else (prepared or {}).get('source'),
                            'review_status': 'verified' if unique else 'pending',
                            'candidates': [] if unique else candidates,
                            'flags': ([] if unique else (prepared or {}).get('flags', [])) + (['ambiguous_asset_binding'] if len(bindings) > 1 else []),
                            'outside_fraction': (prepared or {}).get('outside_fraction')},
            'height_status': 'estimated', 'occupancy_status': 'unknown'}


class BusinessView(APIView):
    permission_classes = [InteractiveBusinessPermission]
    http_method_names = ['get', 'head', 'options']

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response['Cache-Control'] = 'private, no-store'
        response['Vary'] = 'Authorization, Origin'
        return response


class InteractiveSearchView(BusinessView):
    def get(self, request):
        query = request.query_params.get('q', '').strip()
        mode = request.query_params.get('mode', 'code')
        if mode not in ('code', 'owner') or len(query) < 2 or len(query) > 100:
            return Response({'detail': 'Usa entre 2 y 100 caracteres y búsqueda code u owner.'}, status=400)
        parcels = Parcel.objects.all()
        if mode == 'owner':
            today = timezone.localdate()
            owners = ParcelOwnership.objects.filter(is_active=True, persona__is_deleted=False,
                    persona__nombre_completo__icontains=query).filter(
                    Q(fecha_inicio__isnull=True) | Q(fecha_inicio__lte=today)).filter(
                    Q(fecha_fin__isnull=True) | Q(fecha_fin__gte=today))
            parcels = parcels.filter(pk__in=owners.values('parcela_id'))
        else:
            parcels = parcels.filter(codigo_parcela__icontains=query)
        return Response({'results': [parcel_summary(parcel) for parcel in parcels.order_by('codigo_parcela')[:25]], 'limit': 25})


class InteractiveParcelView(BusinessView):
    def get(self, request, parcel_id):
        parcel = get_object_or_404(Parcel.objects.all(), pk=parcel_id)
        if request.query_params.get('code', parcel.codigo_parcela) != parcel.codigo_parcela:
            return Response({'detail': 'El código de parcela cambió. Actualiza la cartografía antes de operar.'}, status=409)
        index = private_index()
        geometry_valid = current_geometry(parcel.pk, index)
        owners = ParcelOwnership.objects.filter(parcela=parcel, persona__is_deleted=False).select_related('persona').order_by('-is_active', 'id')
        buildings = []
        explicit_ids = set(GeoAsset.objects.filter(parcela=parcel).values_list('properties__interactive_feature_id', flat=True)) - {None, ''}
        candidate_ids = {fid for fid, record in index.get('buildings', {}).items()
                         if geometry_valid and any(c['parcel_id'] == parcel.pk for c in record.get('candidates', []))}
        for fid in sorted(explicit_ids | candidate_ids):
            record = building_record(fid, index)
            if record and (not record['parcel'] or record['parcel']['id'] == parcel.pk):
                buildings.append(record)
        return Response(dict(parcel_summary(parcel), address=parcel.referencia_direccion,
            sector={'value': None, 'status': 'pending'}, available_area_m2={'value': None, 'status': 'pending'},
            geometry_area_m2={'value': index['parcels'][str(parcel.pk)]['area_m2_estimated'] if geometry_valid else None,
                              'status': 'estimated' if geometry_valid else 'pending', 'source': 'ParcelMapGeometry / EPSG:32719'},
            geometry_status='verified_snapshot' if geometry_valid else 'pending_refresh',
            ownerships=[{'id': owner.pk, 'person': {'id': owner.persona_id, 'name': owner.persona.nombre_completo},
                         'role': owner.tipo, 'is_active': owner.is_active, 'state': ownership_state(owner),
                         'start_date': owner.fecha_inicio, 'end_date': owner.fecha_fin} for owner in owners],
            buildings=buildings, assets=[asset_summary(asset) for asset in GeoAsset.objects.filter(parcela=parcel).select_related('category')]))


class InteractiveBuildingView(BusinessView):
    def get(self, request, feature_id):
        record = building_record(feature_id, private_index())
        if record is None:
            return Response({'detail': 'Huella desconocida o índice GIS pendiente de preparación.'}, status=404)
        return Response(record)
