import gzip
import hashlib
import json
import math

from django.core.cache import cache
from django.http import HttpResponse, FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView

from apps.core.permissions import ReadOnlyOrOperator, has_role_at_least
from apps.geo_operations.services.geometry import _distance_m
from .catalog import LAYERS, collection, layer_catalog
from .conf import DEFAULT_BBOX, option
from .models import Dataset, AnalysisJob, LayerPreference, OperationalScenario
from .providers import weather, satellite_search
from .serializers import (DatasetSerializer, JobCreate, JobSerializer, PreferenceSerializer,
    ProfileQuery, ScenarioSerializer, SatelliteQuery, WeatherQuery)
from .terrain import artifact_path, elevation, grid_for, height_tile


class TerritorialPermission(ReadOnlyOrOperator):
    def has_permission(self, request, view):
        return super().has_permission(request, view) and bool(request.user.is_active)


class ProviderThrottle(UserRateThrottle):
    rate = '30/min'
    scope = 'territorial-provider'


class JobThrottle(UserRateThrottle):
    rate = '10/min'
    scope = 'territorial-jobs'


def private_json(request, data, max_age=30):
    body = json.dumps(data, separators=(',', ':'), ensure_ascii=False).encode()
    etag = '"' + hashlib.sha256(body).hexdigest() + '"'
    response = HttpResponse(status=304) if request.headers.get('If-None-Match') == etag else HttpResponse(body, content_type='application/json')
    response['ETag'] = etag
    response['Cache-Control'] = f'private, max-age={max_age}'
    response['Vary'] = 'Authorization, Origin'
    return response


class ManifestView(APIView):
    permission_classes = [TerritorialPermission]

    def get(self, request):
        layers = cache.get('territorial-layer-manifest')
        if layers is None:
            layers = layer_catalog()
            cache.set('territorial-layer-manifest', layers, 30)
        datasets = DatasetSerializer(Dataset.objects.filter(active=True), many=True).data
        return Response({'name': 'Foresta de Zapallar', 'bbox': DEFAULT_BBOX, 'layers': layers, 'datasets': datasets,
            'weather_mode': option('OPEN_METEO_MODE', 'disabled'),
            'capabilities': {'viewer': True, 'hydrology': True, 'viewshed': True, 'routing': True,
                'sentinel_catalog': True, 'fwi': False, 'hydraulic_simulation': False},
            'worker': 'python manage.py process_territorial_jobs',
            'limitations': ['Sin DEM importado se muestra el elipsoide de referencia, sin relieve inventado.',
                'Resultados experimentales no sustituyen inspecciones, ingeniería hidráulica ni planes oficiales.']})


class LayerView(APIView):
    permission_classes = [TerritorialPermission]

    def get(self, request, layer):
        if layer not in {x[0] for x in LAYERS}:
            return Response({'detail': 'Capa desconocida.'}, status=404)
        search = str(request.query_params.get('search', ''))[:80]
        key = 'territorial-layer-' + layer
        data = None if search else cache.get(key)
        if data is None:
            data = collection(layer, search)
            if not search:
                cache.set(key, data, 30)
        return private_json(request, data)


class PreferenceView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        row = LayerPreference.objects.filter(user=request.user).first()
        return Response(row.configuration if row else {'layers': {}, 'mode': '3D', 'exaggeration': 1})

    def put(self, request):
        serializer = PreferenceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        row, _ = LayerPreference.objects.update_or_create(user=request.user, defaults={'configuration': serializer.validated_data})
        return Response(row.configuration)


class WeatherView(APIView):
    permission_classes = [TerritorialPermission]
    throttle_classes = [ProviderThrottle]

    def get(self, request):
        serializer = WeatherQuery(data={'position': [request.query_params.get('longitude'), request.query_params.get('latitude')],
            **{k: request.query_params[k] for k in ['start', 'end'] if k in request.query_params}})
        serializer.is_valid(raise_exception=True)
        p = serializer.validated_data
        return Response(weather(p['position'][1], p['position'][0], p.get('start'), p.get('end')))


class SatelliteView(APIView):
    permission_classes = [TerritorialPermission]
    throttle_classes = [ProviderThrottle]

    def get(self, request):
        serializer = SatelliteQuery(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        p = serializer.validated_data
        return Response(satellite_search(p['start'], p['end'], p['clouds'], source=p['source']))


class TerrainTileView(APIView):
    permission_classes = [TerritorialPermission]

    def get(self, request, dataset_id, z, x, y):
        dataset = get_object_or_404(Dataset, pk=dataset_id, active=True, kind__in=['DEM', 'DSM'])
        try:
            tile = height_tile(dataset, z, x, y)
        except (ValueError, FileNotFoundError):
            return Response({'detail': 'Tesela no disponible en el DEM.'}, status=404)
        return private_json(request, tile, 86400)


class ProfileView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [ProviderThrottle]

    def post(self, request):
        serializer = ProfileQuery(data=request.data)
        serializer.is_valid(raise_exception=True)
        p = serializer.validated_data
        grid = grid_for(p['dataset'])
        points = p['points']
        lengths = [_distance_m(a, b) for a, b in zip(points, points[1:])]
        total = sum(lengths)
        if total <= 0 or total > 100000:
            raise serializers.ValidationError('Perfil entre 0 y 100 km requerido.')
        samples = []
        for i in range(p['samples']):
            distance = i * total / (p['samples'] - 1)
            remaining = distance
            index = 0
            while index < len(lengths) - 1 and remaining > lengths[index]:
                remaining -= lengths[index]; index += 1
            fraction = min(1, remaining / lengths[index]) if lengths[index] else 0
            a, b = points[index], points[index + 1]
            coordinate = [a[j] + (b[j] - a[j]) * fraction for j in range(2)]
            height = elevation(grid, *coordinate)
            samples.append({'distance_m': round(distance, 2), 'elevation_m': round(height, 2) if height is not None else None,
                'position': coordinate})
        return Response({'samples': samples, 'distance_m': round(total, 2), 'vertical_datum': p['dataset'].vertical_datum,
            'resolution_m': p['dataset'].resolution_m, 'method': 'Haversine sobre WGS84 esférico; alturas interpoladas del DSM.',
            'limitations': 'Distancia horizontal aproximada; perfil limitado por resolución/datum del DEM.'})


class FireContextView(APIView):
    permission_classes = [TerritorialPermission]
    throttle_classes = [ProviderThrottle]

    def get(self, request):
        dem_id = serializers.UUIDField().run_validation(request.query_params.get('dem'))
        dem = get_object_or_404(Dataset, pk=dem_id, active=True, kind__in=['DEM', 'DSM'])
        satellite = None
        if request.query_params.get('satellite'):
            satellite_id = serializers.UUIDField().run_validation(request.query_params['satellite'])
            satellite = get_object_or_404(Dataset, pk=satellite_id, active=True, kind='SATELLITE')
        try:
            from .fire_context import build_context
            return Response(build_context(dem, satellite))
        except ValueError as exc:
            raise serializers.ValidationError(f'No se pudo preparar terreno/vegetación: {exc}') from exc
        except (OSError, KeyError) as exc:
            raise serializers.ValidationError(
                'Falta un archivo de terreno, agua o NDVI válido. Revisa los datos territoriales importados.'
            ) from exc


class SatelliteImageView(APIView):
    permission_classes = [TerritorialPermission]

    def get(self, request, dataset_id, product):
        row = get_object_or_404(Dataset, pk=dataset_id, active=True,
            kind__in=['DEM', 'DSM'] if product == 'HILLSHADE' else ['SATELLITE'])
        if product not in ['TRUE_COLOR', 'FALSE_COLOR', 'NDVI', 'NDMI', 'NBR', 'HILLSHADE']:
            return Response({'detail': 'Producto desconocido.'}, status=404)
        path = artifact_path(f'datasets/{row.pk}/{product}.png')
        if not path.is_file():
            return Response({'detail': 'Producto aún no procesado.'}, status=404)
        response = FileResponse(path.open('rb'), content_type='image/png')
        response['Cache-Control'] = 'private, max-age=86400'
        response['Vary'] = 'Authorization, Origin'
        return response


class VectorDatasetView(APIView):
    permission_classes = [TerritorialPermission]

    def get(self, request, dataset_id):
        row = get_object_or_404(Dataset, pk=dataset_id, active=True, kind='VECTOR')
        try:
            with gzip.open(artifact_path(row.artifact), 'rt', encoding='utf-8') as handle:
                return private_json(request, json.load(handle), 86400)
        except FileNotFoundError:
            return Response({'detail': 'Archivo no disponible.'}, status=404)


class JobViewSet(viewsets.GenericViewSet):
    permission_classes = [TerritorialPermission]
    throttle_classes = [JobThrottle]
    serializer_class = JobSerializer
    pagination_class = None

    def get_throttles(self):
        return [JobThrottle()] if self.action in ['create', 'cancel'] else []

    def get_queryset(self):
        qs = AnalysisJob.objects.all()
        return qs if has_role_at_least(self.request.user, 'ADMINISTRADOR') else qs.filter(created_by=self.request.user)

    def list(self, request):
        return Response(self.get_serializer(self.get_queryset()[:100], many=True).data)

    def retrieve(self, request, pk=None):
        return Response(self.get_serializer(self.get_object()).data)

    def create(self, request):
        serializer = JobCreate(data=request.data)
        serializer.is_valid(raise_exception=True)
        p = serializer.validated_data
        # Reuse completed/pending identical requests; failed/cancelled jobs can be retried.
        for previous in self.get_queryset().filter(created_by=request.user, kind=p['kind'], dataset=p['dataset'],
                status__in=['PENDING', 'RUNNING', 'COMPLETED'])[:100]:
            if previous.parameters == p['parameters']:
                if previous.status == 'COMPLETED' and previous.kind == 'HYDROLOGY':
                    from .water import water_signature
                    if (not artifact_path(f'jobs/{previous.pk}/result.json.gz').is_file()
                            or previous.result.get('hydrology_products_version', 1) < 6
                            or previous.result.get('water_signature') != water_signature()):
                        continue
                return Response(self.get_serializer(previous).data)
        if AnalysisJob.objects.filter(created_by=request.user, status__in=['PENDING', 'RUNNING']).count() >= 3:
            return Response({'detail': 'Máximo tres análisis pendientes por usuario.'}, status=429)
        row = AnalysisJob.objects.create(created_by=request.user, **p)
        return Response(self.get_serializer(row).data, status=202)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        row = self.get_object()
        if row.status in ['PENDING', 'RUNNING']:
            row.cancel_requested = True
            if row.status == 'PENDING':
                row.status = 'CANCELLED'; row.finished_at = timezone.now()
            row.save(update_fields=['cancel_requested', 'status', 'finished_at'])
        return Response(self.get_serializer(row).data)

    @action(detail=True, methods=['get'], url_path='layers/(?P<layer>[a-z]+)')
    def layers(self, request, pk=None, layer=None):
        row = self.get_object()
        if row.status != 'COMPLETED':
            return Response({'detail': 'Análisis aún no disponible.'}, status=409)
        try:
            with gzip.open(artifact_path(f'jobs/{row.pk}/result.json.gz'), 'rt', encoding='utf-8') as handle:
                data = json.load(handle)
            output = data.get('layers', {}).get(layer)
            if output is None:
                return Response({'detail': 'Capa desconocida.'}, status=404)
            return private_json(request, output, 86400)
        except FileNotFoundError:
            return Response({'detail': 'Falta artefacto de análisis. Reprocesa el origen.'}, status=409)


class ScenarioViewSet(viewsets.ModelViewSet):
    permission_classes = [TerritorialPermission]
    serializer_class = ScenarioSerializer

    def get_queryset(self):
        qs = OperationalScenario.objects.all().order_by('-updated_at')
        return qs if has_role_at_least(self.request.user, 'ADMINISTRADOR') else qs.filter(created_by=self.request.user)

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)
