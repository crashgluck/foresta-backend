import gzip
import hashlib
import json
import tempfile
from pathlib import Path

from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIClient

from apps.accounts.models import User
from .interactive_views import scene_root


class InteractiveSceneTests(SimpleTestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User(email='scene@example.invalid', role='CONSULTA', is_active=True)

    def test_all_files_require_authentication_and_mutations_are_rejected(self):
        url = '/api/v1/territorial/interactive/manifest/'
        self.assertEqual(self.client.get(url).status_code, 401)
        self.client.force_authenticate(self.user)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn('private', response['Cache-Control'])
        self.assertIn('Authorization', response['Vary'])
        self.assertEqual(self.client.get(url, HTTP_IF_NONE_MATCH=response['ETag']).status_code, 304)
        self.assertEqual(self.client.post(url, {}).status_code, 403)
        self.user.role = 'OPERADOR'
        self.assertEqual(self.client.post(url, {}).status_code, 405)
        self.user.is_active = False
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_prepared_resources_are_finite_bounded_and_identified(self):
        self.client.force_authenticate(self.user)
        manifest = self.client.get('/api/v1/territorial/interactive/manifest/').json()
        self.assertEqual(manifest['transform']['local_crs'], 'EPSG:32719')
        self.assertEqual(len(manifest['controls']), 3)
        self.assertFalse(manifest['glb_assessment']['used'])
        for record in [manifest['terrain'], *manifest['layers']]:
            url = '/api/v1/territorial/interactive/resources/' + record['file'] + '/'
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response['Content-Encoding'], 'gzip')
            raw = b''.join(response.streaming_content)
            self.assertEqual(hashlib.sha256(raw).hexdigest(), record['sha256'])
            data = json.loads(gzip.decompress(raw))
            if 'features' in data:
                self.assertEqual(len(data['features']), record['count'])
                ids = [feature['id'] for feature in data['features']]
                self.assertEqual(len(ids), len(set(ids)))
                for feature in data['features']:
                    self.assertNotIn('persona', feature['properties'])
                    self.assertNotIn('rut', feature['properties'])
                    if record['id'] == 'parcels':
                        self.assertTrue(feature['properties']['parcel_id'])
                    else:
                        self.assertTrue(feature['properties']['source_id'])
            else:
                self.assertEqual(len(data['values']), data['width'] * data['height'])
                valid = [v for v in data['values'] if v is not None]
                self.assertGreater(max(valid) - min(valid), 10)
            self.assertEqual(self.client.get(url, HTTP_IF_NONE_MATCH=response['ETag']).status_code, 304)
            self.assertEqual(APIClient().get(url).status_code, 401)

    def test_missing_package_and_unknown_paths(self):
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get('/api/v1/territorial/interactive/resources/db.sqlite3/').status_code, 404)
        self.assertEqual(self.client.get('/api/v1/territorial/interactive/resources/terrain-000000000000.json.gz/').status_code, 404)
        with tempfile.TemporaryDirectory() as folder, override_settings(INTERACTIVE_FOREST_ROOT=Path(folder)):
            self.assertEqual(scene_root(), Path(folder))
            response = self.client.get('/api/v1/territorial/interactive/manifest/')
            self.assertEqual(response.status_code, 404)
            self.assertEqual(response.data['code'], 'scene_not_prepared')
