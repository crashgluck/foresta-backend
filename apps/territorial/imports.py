import hashlib
import json
import uuid

from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.geo_operations.services.geometry import validate_geojson_geometry
from .models import AnalysisJob, Dataset
from .processing import save_json
from .serializers import JobSerializer, FiniteFloat
from .terrain import artifact_path
from .views import TerritorialPermission, JobThrottle


class UploadMetadata(serializers.Serializer):
    name = serializers.CharField(max_length=180)
    kind = serializers.ChoiceField(choices=['DEM', 'DSM', 'VECTOR'])
    vertical_datum = serializers.CharField(max_length=100, required=False, default='Sin especificar')
    resolution_m = FiniteFloat(min_value=.05, max_value=250, default=30)
    units = serializers.ChoiceField(choices=['m'], default='m')
    acquired_at = serializers.DateTimeField(required=False, allow_null=True, default=None)


class UploadView(APIView):
    permission_classes = [TerritorialPermission]
    throttle_classes = [JobThrottle]

    def post(self, request):
        if int(request.META.get('CONTENT_LENGTH') or 0) > 101_000_000:
            raise serializers.ValidationError('Máximo 100 MB por archivo.')
        metadata = UploadMetadata(data=request.data)
        metadata.is_valid(raise_exception=True)
        p = metadata.validated_data
        upload = request.FILES.get('file')
        if not upload or upload.size > 100_000_000:
            raise serializers.ValidationError('Adjunta un archivo de hasta 100 MB.')
        if p['kind'] == 'VECTOR':
            if upload.size > 5_000_000:
                raise serializers.ValidationError('GeoJSON: máximo 5 MB.')
            try:
                raw = upload.read()
                data = json.loads(raw)
            except (ValueError, UnicodeError):
                raise serializers.ValidationError('Archivo GeoJSON inválido.') from None
            if not isinstance(data, dict) or data.get('type') != 'FeatureCollection' or not isinstance(data.get('features'), list):
                raise serializers.ValidationError('Se requiere un FeatureCollection GeoJSON WGS84.')
            if data.get('crs') or len(data['features']) > 5000:
                raise serializers.ValidationError('GeoJSON RFC 7946 WGS84, sin CRS alternativo; máximo 5000 entidades.')
            clean = []
            bbox = [180., 90., -180., -90.]
            vertices = 0
            for item in data['features']:
                if not isinstance(item, dict) or item.get('type') != 'Feature':
                    raise serializers.ValidationError('Entidad GeoJSON inválida.')
                try:
                    summary = validate_geojson_geometry(item.get('geometry'))
                except Exception:
                    raise serializers.ValidationError('Geometría inválida. Admite Point, LineString y Polygon en WGS84.') from None
                vertices += summary.vertex_count
                if vertices > 50000:
                    raise serializers.ValidationError('Máximo 50.000 vértices por archivo.')
                box = summary.bbox
                bbox = [min(bbox[0], box[0]), min(bbox[1], box[1]), max(bbox[2], box[2]), max(bbox[3], box[3])]
                # Discard untrusted HTML/styles and arbitrary property graphs.
                props = item.get('properties') or {}
                if not isinstance(props, dict):
                    raise serializers.ValidationError('Propiedades inválidas.')
                clean.append({'type': 'Feature', 'geometry': item['geometry'],
                    'properties': {'name': str(props.get('name', props.get('title', 'Entidad importada')))[:180]}})
            if not clean:
                raise serializers.ValidationError('El archivo no contiene entidades.')
            digest = hashlib.sha256(raw).hexdigest()
            row = Dataset.objects.filter(checksum=digest, active=True).first()
            if not row:
                row = Dataset.objects.create(name=p['name'], kind='VECTOR', source='Archivo importado por usuario',
                    bbox=bbox, acquired_at=p['acquired_at'], checksum=digest,
                    metadata={'features': len(clean), 'vertices': vertices, 'uploaded_by': request.user.pk})
                row.artifact = save_json(f'datasets/{row.pk}/vector.json.gz', {'type': 'FeatureCollection', 'features': clean})
                row.save(update_fields=['artifact'])
            return Response({'dataset_id': str(row.pk), 'status': 'COMPLETED'}, status=201)
        header = upload.read(4)
        from .administration import processing_enabled
        from .extent import territory_bbox
        if not processing_enabled():
            raise serializers.ValidationError('Procesamiento GIS no habilitado en este servidor. Importa un paquete procesado en tu computador.')
        try:
            bbox = territory_bbox(.07)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from None
        if header not in [b'II*\x00', b'MM\x00*', b'II+\x00', b'MM\x00+']:
            raise serializers.ValidationError('Se requiere un TIFF/BigTIFF válido; la extensión no basta.')
        upload.seek(0)
        if AnalysisJob.objects.filter(created_by=request.user, status__in=['PENDING', 'RUNNING']).count() >= 3:
            return Response({'detail': 'Máximo tres análisis pendientes por usuario.'}, status=429)
        relative = f'uploads/{uuid.uuid4()}.tif'
        path = artifact_path(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('wb') as handle:
            for chunk in upload.chunks():
                handle.write(chunk)
        params = {**p, 'bbox': bbox, 'acquired_at': p['acquired_at'].isoformat() if p['acquired_at'] else None, 'upload_artifact': relative}
        row = AnalysisJob.objects.create(kind='IMPORT_RASTER', parameters=params, created_by=request.user)
        return Response(JobSerializer(row).data, status=202)
