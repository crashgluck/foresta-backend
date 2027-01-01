"""Authenticated delivery of precomputed immutable scene files; no GIS work in HTTP."""
import hashlib
import json
from pathlib import Path
import re

from django.http import FileResponse, HttpResponse
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from .views import TerritorialPermission
from .conf import option


def scene_root():
    return Path(option('INTERACTIVE_FOREST_ROOT', str(Path(__file__).parent / 'data' / 'interactive')))


class InteractiveSceneView(APIView):
    permission_classes = [TerritorialPermission]
    http_method_names = ['get', 'head', 'options']

    def get(self, request, resource=None):
        root = scene_root().resolve()
        if resource is not None and not re.fullmatch(r'(terrain|parcels|roads|buildings|vegetation|cover|sector)-[0-9a-f]{12}\.json\.gz', resource):
            raise NotFound('Recurso desconocido.')
        path = (root / (resource or 'manifest.json')).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            if resource is None:
                return Response({'detail': 'No hay recursos preparados para Foresta interactiva.', 'code': 'scene_not_prepared'}, status=404)
            raise NotFound('Falta un recurso de la escena. Regenera el paquete GIS.')
        if resource is None:
            body = path.read_bytes()
            try:
                manifest = json.loads(body)
            except ValueError:
                return Response({'detail': 'El manifiesto preparado no es válido.'}, status=503)
            if manifest.get('schema_version') != 1:
                return Response({'detail': 'Versión de recursos no compatible.'}, status=503)
            etag = '"' + hashlib.sha256(body).hexdigest() + '"'
            response = HttpResponse(status=304) if request.headers.get('If-None-Match') == etag else HttpResponse(body, content_type='application/json')
            response['Cache-Control'] = 'private, no-cache'
        else:
            etag = '"' + resource + '"'
            response = HttpResponse(status=304) if request.headers.get('If-None-Match') == etag else FileResponse(path.open('rb'), content_type='application/json')
            if response.status_code == 200:
                response['Content-Encoding'] = 'gzip'
            response['Cache-Control'] = 'private, max-age=3600'
        response['ETag'] = etag
        response['Vary'] = 'Authorization, Origin'
        response['X-Content-Type-Options'] = 'nosniff'
        return response
