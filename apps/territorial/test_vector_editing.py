import gzip
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.accounts.models import User
from .models import Dataset
from .terrain import artifact_path


class VectorEditingTests(TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        override = override_settings(TERRITORIAL_DATA_ROOT=Path(self.folder.name))
        override.enable()
        self.addCleanup(override.disable)
        self.user = User.objects.create_user(email='vector-test@example.invalid', password='test', role='OPERADOR')
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.geometry = {'type': 'Polygon', 'coordinates': [[[-71.29, -32.54], [-71.289, -32.54], [-71.289, -32.539], [-71.29, -32.54]]]}

    def create_layer(self):
        response = self.client.post('/api/v1/territorial/vectors/', {'name': 'Edificios', 'map_type': 'buildings'}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def test_crud_persists_geometry_and_style_with_revision_conflicts(self):
        layer = self.create_layer()
        url = f'/api/v1/territorial/vectors/{layer["layer"]["id"]}/'
        response = self.client.post(url + 'features/', {
            'revision': 0, 'geometry': self.geometry, 'properties': {'name': 'Casa', 'buildingCategory': 'house', 'owner_email': 'PRIVATE'}
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        identifier = response.data['features'][0]['id']
        feature_url = url + f'features/{identifier}/'
        self.assertNotIn('owner_email', response.data['features'][0]['properties'])
        response = self.client.patch(feature_url, {'revision': 1, 'properties': {
            'name': 'Bodega', 'buildingCategory': 'warehouse', 'color': '#345678', 'height_m': 6
        }}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['revision'], 2)
        stale = self.client.delete(feature_url, {'revision': 1}, format='json')
        self.assertEqual(stale.status_code, 409)
        get = self.client.get(url)
        self.assertEqual(get.json()['features'][0]['properties']['height_m'], 6)
        self.assertIn('max-age=0', get['Cache-Control'])
        artifact = Dataset.objects.get(pk=layer['layer']['id']).artifact
        rename = self.client.patch(url, {'revision': 2, 'name': 'Levantamiento', 'color': '#abcdef'}, format='json')
        self.assertEqual(rename.status_code, 200, rename.data)
        self.assertEqual(rename.data['layer']['color'], '#abcdef')
        self.assertEqual(Dataset.objects.get(pk=layer['layer']['id']).artifact, artifact)
        with patch('django.db.models.query.QuerySet.update', return_value=0):
            conflict = self.client.patch(url, {'revision': 3, 'name': 'Conflicting'}, format='json')
        self.assertEqual(conflict.status_code, 409)
        self.assertTrue(artifact_path(artifact).is_file())
        self.assertEqual(self.client.delete(feature_url, {'revision': 3}, format='json').status_code, 200)
        self.assertEqual(self.client.get(url).json()['features'], [])
        self.assertEqual(self.client.delete(url, {'revision': 4}, format='json').status_code, 204)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertFalse(Dataset.objects.get(pk=layer['layer']['id']).active)

    def test_legacy_import_edits_and_failed_write_keeps_current_document(self):
        value = {'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'geometry': self.geometry, 'properties': {'name': 'Original'}}]}
        file = SimpleUploadedFile('test.geojson', json.dumps(value).encode())
        response = self.client.post('/api/v1/territorial/uploads/', {'name': 'Dron', 'kind': 'VECTOR', 'map_type': 'buildings', 'file': file}, format='multipart')
        self.assertEqual(response.status_code, 201, response.data)
        row = Dataset.objects.get(pk=response.data['dataset_id'])
        # Existing deployments have documents with no feature IDs.
        with gzip.open(artifact_path(row.artifact), 'wt') as handle:
            json.dump(value, handle)
        url = f'/api/v1/territorial/vectors/{row.pk}/'
        self.assertEqual(self.client.get(url).json()['features'][0]['id'], '0')
        with patch('apps.territorial.processing.save_json', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                self.client.patch(url, {'revision': 0, 'name': 'Changed'}, format='json')
        row.refresh_from_db()
        self.assertEqual(row.name, 'Dron')
        self.assertEqual(self.client.get(url).json()['revision'], 0)
        result = self.client.patch(url + 'features/0/', {'revision': 0, 'properties': {'color': '#ff9900'}}, format='json')
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(result.data['features'][0]['id'], '0')

    def test_reader_can_view_and_cannot_mutate_or_send_invalid_geometry(self):
        layer = self.create_layer()
        url = f'/api/v1/territorial/vectors/{layer["layer"]["id"]}/'
        invalid = self.client.post(url + 'features/', {'revision': 0, 'geometry': {'type': 'Point', 'coordinates': [999, 1]}}, format='json')
        self.assertEqual(invalid.status_code, 400)
        reader = User.objects.create_user(email='vector-reader@example.invalid', password='test', role='CONSULTA')
        self.client.force_authenticate(reader)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.patch(url, {'revision': 0, 'name': 'Change'}, format='json').status_code, 403)
        self.assertEqual(self.client.post(url + 'features/', {'revision': 0, 'geometry': self.geometry}, format='json').status_code, 403)
