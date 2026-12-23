from django.db import OperationalError, transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import APIException, NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Dataset
from .terrain import artifact_path
from .vector_data import MAP_TYPES, BUILDING_TYPES, read_vector, vector_document, write_revision, clean_properties
from .views import TerritorialPermission, private_json


class Conflict(APIException):
    status_code = 409
    default_detail = 'La capa cambió. Actualízala antes de guardar otra vez.'


class LayerFields(serializers.Serializer):
    name = serializers.CharField(max_length=180, required=False)
    map_type = serializers.ChoiceField(choices=MAP_TYPES, required=False)
    color = serializers.RegexField(r'^#[0-9a-fA-F]{6}$', allow_null=True, required=False)
    building_category = serializers.ChoiceField(choices=BUILDING_TYPES, required=False)


class VectorLayerCreateView(APIView):
    permission_classes = [TerritorialPermission]

    def post(self, request):
        form = LayerFields(data=request.data)
        form.is_valid(raise_exception=True)
        attrs = form.validated_data
        if not attrs.get('name'):
            raise serializers.ValidationError('Indica el nombre de la capa.')
        path = None
        try:
            with transaction.atomic():
                row = Dataset(name=attrs.pop('name'), kind='VECTOR', source='Edición del mapa',
                    metadata={**attrs, 'uploaded_by': request.user.pk, 'vector_revision': 0, 'features': 0, 'vertices': 0})
                path, row.checksum, row.bbox, _, document = write_revision(row, {'type': 'FeatureCollection', 'features': []})
                row.artifact = path
                row.save(force_insert=True)
            return Response(vector_document(row, document), status=201)
        except Exception:
            if path:
                artifact_path(path).unlink(missing_ok=True)
            raise


class VectorLayerView(APIView):
    permission_classes = [TerritorialPermission]

    def get(self, request, dataset_id):
        row = get_object_or_404(Dataset, pk=dataset_id, kind='VECTOR', active=True)
        return private_json(request, vector_document(row), max_age=0)

    def mutate(self, request, dataset_id, action, feature_id=None):
        if not isinstance(request.data, dict):
            raise serializers.ValidationError('Se requiere un objeto JSON.')
        path, original_artifact = None, None
        try:
            with transaction.atomic():
                row = get_object_or_404(Dataset.objects.select_for_update(), pk=dataset_id, kind='VECTOR', active=True)
                revision = request.data.get('revision')
                if type(revision) is not int or revision != row.metadata.get('vector_revision', 0):
                    raise Conflict()
                original_metadata, original_artifact = row.metadata.copy(), row.artifact
                if action == 'delete_layer':
                    changed = Dataset.objects.filter(pk=row.pk, metadata=original_metadata, active=True).update(active=False)
                    if not changed:
                        raise Conflict()
                    return Response(status=204)
                document = read_vector(row)
                if action == 'layer':
                    form = LayerFields(data=request.data)
                    form.is_valid(raise_exception=True)
                    attrs = form.validated_data.copy()
                    row.name = attrs.pop('name', row.name)
                    row.metadata.update(attrs)
                elif action == 'create':
                    import uuid
                    document['features'].append({'type': 'Feature', 'id': str(uuid.uuid4()),
                        'geometry': request.data.get('geometry'), 'properties': request.data.get('properties') or {}})
                else:
                    feature = next((f for f in document['features'] if str(f['id']) == feature_id), None)
                    if feature is None:
                        raise NotFound('El elemento ya no está disponible.')
                    if action == 'delete':
                        document['features'].remove(feature)
                    else:
                        if 'geometry' in request.data:
                            feature['geometry'] = request.data['geometry']
                        if 'properties' in request.data:
                            feature['properties'] = clean_properties({**feature.get('properties', {}), **request.data['properties']})
                path, checksum, bbox, vertices, document = write_revision(row, document)
                row.metadata.update(vector_revision=revision + 1, features=len(document['features']), vertices=vertices)
                changed = Dataset.objects.filter(pk=row.pk, metadata=original_metadata, artifact=original_artifact, active=True).update(
                    artifact=path, checksum=checksum, bbox=bbox, metadata=row.metadata, name=row.name)
                if not changed:
                    raise Conflict()
                row.artifact = path
            return Response(vector_document(row, document), status=201 if action == 'create' else 200)
        except Exception as error:
            if path and path != original_artifact:
                artifact_path(path).unlink(missing_ok=True)
            if isinstance(error, OperationalError) and 'lock' in str(error).lower():
                raise Conflict() from error
            raise

    def patch(self, request, dataset_id):
        return self.mutate(request, dataset_id, 'layer')

    def delete(self, request, dataset_id):
        return self.mutate(request, dataset_id, 'delete_layer')


class VectorFeatureCreateView(VectorLayerView):
    def post(self, request, dataset_id):
        return self.mutate(request, dataset_id, 'create')

    http_method_names = ['post', 'options']


class VectorFeatureView(VectorLayerView):
    def patch(self, request, dataset_id, feature_id):
        return self.mutate(request, dataset_id, 'edit', feature_id)

    def delete(self, request, dataset_id, feature_id):
        return self.mutate(request, dataset_id, 'delete', feature_id)

    http_method_names = ['patch', 'delete', 'options']
