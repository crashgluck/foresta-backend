import importlib.util
import shutil
import tempfile
from urllib.parse import urlencode

from django.http import FileResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import IsAdminOrSuperAdmin
from .bundles import import_bundle, export_bundle, activate_dataset, MAX_PACKAGE
from .conf import data_root, option
from .extent import territory_bbox
from .models import Dataset, AnalysisJob
from .worker_db import refresh_worker_connections
from .serializers import DatasetSerializer, JobSerializer, SatelliteQuery, FiniteFloat
from .views import JobThrottle
from .terrain import artifact_path


def processing_enabled():
    return str(option('TERRITORIAL_PROCESSING_ENABLED', 'false')).lower() in ('true', '1', 'yes')


def diagnostics():
    root = data_root()
    writable = False
    free = None
    try:
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=root) as handle:
            handle.write(b'foresta-storage-check')
        writable = True
        free = shutil.disk_usage(root).free
    except OSError:
        pass
    modules = {}
    for name in ('rasterio', 'numpy', 'pyproj', 'shapely', 'PIL'):
        try:
            modules[name] = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            modules[name] = False
    try:
        bbox, boundary_error = territory_bbox(.07), ''
    except ValueError as exc:
        bbox, boundary_error = None, str(exc)
    return {'storage_writable': writable, 'free_bytes': free, 'absolute_storage': root.is_absolute(),
            'processing_enabled': processing_enabled(), 'dependencies_detected': modules,
            'worker_required': True, 'worker_note': 'La detección de paquetes no acredita cron ni librerías nativas; ejecuta territorial_doctor --gis en el worker.',
            'opentopography_configured': bool(option('OPENTOPOGRAPHY_API_KEY')),
            'bbox': bbox, 'boundary_source': 'Envolvente de las parcelas existentes + margen de 0,07°',
            'boundary_error': boundary_error}


class DownloadMetadata(serializers.Serializer):
    demtype = serializers.ChoiceField(choices=['COP30', 'COP90', 'SRTMGL1', 'NASADEM', 'AW3D30'], default='COP30')
    resolution_m = FiniteFloat(min_value=10, max_value=250, default=30)


class TerritorialAdminView(APIView):
    permission_classes = [IsAdminOrSuperAdmin]

    def get(self, request):
        datasets = list(Dataset.objects.filter(kind__in=['DEM', 'DSM', 'SATELLITE']))
        rows = DatasetSerializer(datasets, many=True).data
        for item, row in zip(rows, datasets):
            item['artifact_available'] = bool(row.artifact and artifact_path(row.artifact).is_file()) if row.kind != 'SATELLITE' else artifact_path(f'datasets/{row.pk}/TRUE_COLOR.png').is_file()
        return Response({'diagnostics': diagnostics(), 'datasets': rows,
                         'jobs': JobSerializer(AnalysisJob.objects.filter(kind__in=['IMPORT_RASTER', 'DOWNLOAD_DEM', 'SATELLITE']).order_by('-created_at')[:100], many=True).data})


class TerritorialAdminAction(APIView):
    permission_classes = [IsAdminOrSuperAdmin]
    throttle_classes = [JobThrottle]

    def post(self, request, action):
        try:
            if action == 'import':
                upload = request.FILES.get('file')
                if not upload or upload.size > MAX_PACKAGE:
                    raise serializers.ValidationError('Adjunta un paquete ZIP de hasta 100 MB.')
                row = import_bundle(upload)
                return Response(DatasetSerializer(row).data, status=201)
            if action not in ('download', 'satellite'):
                return Response({'detail': 'Acción desconocida.'}, status=404)
            if not processing_enabled():
                raise serializers.ValidationError('Este servidor recibe datos procesados. Ejecuta la descarga/procesamiento en tu computador e importa el paquete.')
            if AnalysisJob.objects.filter(created_by=request.user, status__in=['PENDING', 'RUNNING']).count() >= 3:
                return Response({'detail': 'Máximo tres trabajos pendientes por usuario.'}, status=429)
            bbox = territory_bbox(.07 if action == 'download' else 0)
            validator = DownloadMetadata(data=request.data) if action == 'download' else SatelliteQuery(data=request.data)
            validator.is_valid(raise_exception=True)
            params = {k: v.isoformat() if hasattr(v, 'isoformat') else v for k, v in validator.validated_data.items()}
            params['bbox'] = bbox
            if action == 'download' and not option('OPENTOPOGRAPHY_API_KEY'):
                raise serializers.ValidationError('Configura OPENTOPOGRAPHY_API_KEY en el servidor/worker.')
            row = AnalysisJob.objects.create(kind='DOWNLOAD_DEM' if action == 'download' else 'SATELLITE',
                                             parameters=params, created_by=request.user)
            return Response(JobSerializer(row).data, status=202)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from None
        except OSError:
            raise serializers.ValidationError('No se pudo almacenar el paquete. Revisa permisos y espacio disponible.') from None


class DatasetAdminAction(APIView):
    permission_classes = [IsAdminOrSuperAdmin]

    def post(self, request, dataset_id):
        row = get_object_or_404(Dataset, pk=dataset_id, kind__in=['DEM', 'DSM'])
        try:
            activate_dataset(row)
        except (ValueError, OSError) as exc:
            raise serializers.ValidationError('No se puede activar: archivo ausente o grilla inválida.') from None
        return Response(DatasetSerializer(row).data)

    def get(self, request, dataset_id):
        row = get_object_or_404(Dataset, pk=dataset_id, kind__in=['DEM', 'DSM', 'SATELLITE'])
        handle = tempfile.SpooledTemporaryFile(max_size=2_000_000)
        try:
            export_bundle(row, handle)
        except (ValueError, OSError):
            handle.close()
            raise serializers.ValidationError('No se pudo exportar: revisa los archivos del modelo.') from None
        handle.seek(0)
        response = FileResponse(handle, as_attachment=True, filename=f'foresta-terrain-{row.pk}.zip')
        response['Cache-Control'] = 'no-store'
        return response


def download_dem(job):
    from .management.commands.import_territorial_dem import Command
    from .processing import ingest_raster
    from .terrain import artifact_path
    api_key = option('OPENTOPOGRAPHY_API_KEY')
    if not api_key:
        raise ValueError('Falta OPENTOPOGRAPHY_API_KEY en el worker.')
    p = job.parameters
    west, south, east, north = p['bbox']
    query = {'demtype': p['demtype'], 'west': west, 'south': south, 'east': east, 'north': north,
             'outputFormat': 'GTiff', 'API_Key': api_key}
    relative = f'sources/{job.pk}/opentopography-{p["demtype"]}.tif'
    path = artifact_path(relative)
    try:
        Command().download('https://portal.opentopography.org/API/globaldem?' + urlencode(query), path)
    except Exception:
        # Upstream exception URLs can contain credentials. Do not chain/log them.
        raise ValueError('OpenTopography no pudo entregar el DEM. Revisa clave, cuota y conectividad.') from None
    row = ingest_raster(str(path), name=f'Foresta · OpenTopography {p["demtype"]}', source=f'OpenTopography {p["demtype"]}',
                        source_url='https://portal.opentopography.org/apidocs/', bbox=p['bbox'], resolution_m=p['resolution_m'],
                        vertical_datum='EGM2008 orthometric' if p['demtype'] in ('COP30', 'COP90') else 'EGM96 orthometric',
                        license_label='Términos OpenTopography y licencia del producto seleccionado')
    row.metadata.update(original_artifact=relative, download_bbox=p['bbox'], native_resolution_m=90 if p['demtype']=='COP90' else 30)
    refresh_worker_connections()
    row.save(update_fields=['metadata'])
    job.dataset = row
    job.save(update_fields=['dataset'])
    return {'dataset_id': str(row.pk), 'resolution_m': row.resolution_m, 'method': 'OpenTopography → GeoTIFF → grilla validada',
            'activation_required': not row.active}
