import hashlib
import json
import uuid

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import AnalysisJob, Dataset
from .processing import save_json
from .serializers import JobSerializer, FiniteFloat
from .terrain import artifact_path
from .views import TerritorialPermission, JobThrottle


class UploadMetadata(serializers.Serializer):
    name = serializers.CharField(max_length=180)
    kind = serializers.ChoiceField(choices=['DEM', 'DSM', 'VECTOR'])
    map_type = serializers.ChoiceField(choices=['other', 'buildings', 'forest', 'scrub', 'grass', 'trees', 'water', 'roads'], required=False)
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
            from .vector_data import clean_collection
            collection, bbox, vertices = clean_collection(data)
            clean = collection['features']
            digest = hashlib.sha256(raw).hexdigest()
            with transaction.atomic():
                row = Dataset.objects.filter(kind='VECTOR', checksum=digest, active=True).first()
                if row is None:
                    row = Dataset(name=p['name'], kind='VECTOR', source='Archivo importado por usuario',
                        bbox=bbox, acquired_at=p['acquired_at'], checksum=digest,
                        metadata={'features': len(clean), 'vertices': vertices, 'uploaded_by': request.user.pk, **({'map_type': p['map_type']} if p.get('map_type') else {})})
                if not row.artifact or not artifact_path(row.artifact).is_file():
                    row.artifact = save_json(f'datasets/{row.pk}/vector.json.gz', {'type': 'FeatureCollection', 'features': clean})
                    if row._state.adding:
                        row.save(force_insert=True)
                    else:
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
