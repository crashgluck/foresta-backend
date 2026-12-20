import gzip
import hashlib
import io
import json
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.core.management import call_command
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.accounts.models import User
from .bundles import import_bundle, export_bundle, activate_dataset
from .models import Dataset, AnalysisJob
from .processing import save_json
from .terrain import grid_for


class AdministrationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.settings_override = override_settings(TERRITORIAL_DATA_ROOT=Path(self.directory.name), TERRITORIAL_PROCESSING_ENABLED=False)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.user = User.objects.create_user(email='territory-admin@example.invalid', password='test-password', role='ADMINISTRADOR')
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.row = Dataset.objects.create(name='Terrain test', kind='DEM', source='Test fixture', checksum='a'*64,
            resolution_m=30, bbox=[-71.32, -32.56, -71.26, -32.50], active=True)
        self.row.artifact = save_json(f'datasets/{self.row.pk}/heightmap.json.gz', {
            'width': 2, 'height': 2, 'bbox': self.row.bbox, 'values': [100, 200, 300, 400]})
        self.row.save()

    def bundle(self):
        result = io.BytesIO()
        export_bundle(self.row, result)
        return result.getvalue()

    def test_fire_context_accepts_imported_ndvi_without_gis(self):
        from PIL import Image

        bbox = [-71.29, -32.54, -71.289, -32.539]
        satellite = Dataset.objects.create(
            name='Portable Sentinel', kind='SATELLITE', source='Test fixture',
            bbox=bbox, metadata={'satellite_products_version': 4},
        )
        path = Path(self.directory.name, 'datasets', str(satellite.pk), 'NDVI.png')
        path.parent.mkdir(parents=True)
        image = Image.new('RGBA', (2, 2))
        image.putdata([(44, 175, 78, 255), (77, 156, 76, 255), (99, 143, 75, 255), (0, 0, 0, 0)])
        image.save(path)
        url = '/api/v1/territorial/fire-context/'
        with (
            patch.dict('sys.modules', {'numpy': None, 'shapely': None}),
            patch('apps.territorial.extent.territory_bbox', return_value=bbox),
        ):
            manual = self.client.get(url, {'dem': self.row.pk})
            draft = self.client.get(url, {'dem': self.row.pk, 'satellite': satellite.pk})
            path.unlink()
            missing = self.client.get(url, {'dem': self.row.pk, 'satellite': satellite.pk})
        self.assertEqual(manual.status_code, 200)
        self.assertEqual(manual.data['classes'], [0, 0, 0, 0])
        self.assertEqual(draft.status_code, 200)
        self.assertEqual(draft.data['classes'], [3, 2, 4, 0])
        self.assertIn('estimado', draft.data['classification_method'])
        self.assertEqual(missing.status_code, 400)

    def test_import_does_not_replace_existing_or_activate(self):
        original = Path(self.directory.name, self.row.artifact).read_bytes()
        imported = import_bundle(io.BytesIO(self.bundle()))
        self.assertNotEqual(imported.pk, self.row.pk)
        self.assertFalse(imported.active)
        self.row.refresh_from_db()
        self.assertTrue(self.row.active)
        self.assertEqual(Path(self.directory.name, self.row.artifact).read_bytes(), original)
        self.assertEqual(grid_for(self.row), grid_for(imported))

    def test_activation_and_rollback_preserve_files(self):
        imported = import_bundle(io.BytesIO(self.bundle()))
        activate_dataset(imported)
        self.row.refresh_from_db()
        self.assertFalse(self.row.active)
        activate_dataset(self.row)
        imported.refresh_from_db()
        self.assertFalse(imported.active)
        self.assertEqual(grid_for(imported)['values'], [100, 200, 300, 400])

    def test_missing_artifact_cannot_displace_active_model(self):
        imported = import_bundle(io.BytesIO(self.bundle()))
        Path(self.directory.name, imported.artifact).unlink()
        response = self.client.post(f'/api/v1/territorial/admin/datasets/{imported.pk}/')
        self.assertEqual(response.status_code, 400)
        self.row.refresh_from_db()
        self.assertTrue(self.row.active)

    def test_permissions_for_reader_and_operator(self):
        for role in ['CONSULTA', 'OPERADOR']:
            user = User.objects.create_user(email=f'{role}@example.invalid', password='test', role=role)
            self.client.force_authenticate(user)
            self.assertEqual(self.client.get('/api/v1/territorial/admin/').status_code, 403)
            self.assertEqual(self.client.post('/api/v1/territorial/admin/import/').status_code, 403)
            self.assertEqual(self.client.post(f'/api/v1/territorial/admin/datasets/{self.row.pk}/').status_code, 403)

    def test_package_api_and_export(self):
        upload = SimpleUploadedFile('terrain.zip', self.bundle(), content_type='application/zip')
        result = self.client.post('/api/v1/territorial/admin/import/', {'file': upload}, format='multipart')
        self.assertEqual(result.status_code, 201, result.data)
        self.assertFalse(result.data['active'])
        self.assertNotIn('artifact', result.data)
        self.assertEqual(self.client.get(f'/api/v1/territorial/admin/datasets/{self.row.pk}/').status_code, 200)

    def modified_package(self, change):
        with zipfile.ZipFile(io.BytesIO(self.bundle())) as source:
            payloads = {name: source.read(name) for name in source.namelist()}
        change(payloads)
        result = io.BytesIO()
        with zipfile.ZipFile(result, 'w') as target:
            for name, value in payloads.items(): target.writestr(name, value)
        result.seek(0)
        return result

    def test_path_traversal_and_extra_files_rejected(self):
        for name in ['../outside', '/absolute', 'C:\\escape', 'script.py']:
            with self.assertRaises(ValueError):
                import_bundle(self.modified_package(lambda p: p.update({name: b'bad'})))
        self.assertEqual(Dataset.objects.count(), 1)

    def test_corrupt_checksum_rejected(self):
        with self.assertRaises(ValueError):
            import_bundle(self.modified_package(lambda p: p.update({'heightmap.json.gz': b'changed'})))
        self.assertEqual(Dataset.objects.count(), 1)

    def test_invalid_grid_rejected_even_with_valid_file_hash(self):
        def change(payloads):
            grid = {'width': 2, 'height': 2, 'bbox': self.row.bbox, 'values': [1, 2, None, 4]}
            payloads['heightmap.json.gz'] = gzip.compress(json.dumps(grid).encode())
            manifest = json.loads(payloads['manifest.json'])
            manifest['files']['heightmap.json.gz'] = hashlib.sha256(payloads['heightmap.json.gz']).hexdigest()
            payloads['manifest.json'] = json.dumps(manifest).encode()
        with self.assertRaises(ValueError): import_bundle(self.modified_package(change))

    def test_cpanel_mode_rejects_background_work_without_native_imports(self):
        response = self.client.post('/api/v1/territorial/admin/download/', {'demtype':'COP30'}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(AnalysisJob.objects.count(), 0)
        with patch.dict('sys.modules', {'rasterio': None, 'numpy': None, 'pyproj': None}):
            imported = import_bundle(io.BytesIO(self.bundle()))
            activate_dataset(imported)
            response = self.client.get(f'/api/v1/territorial/terrain/{imported.pk}/0/0/0/')
        self.assertEqual(response.status_code, 200)
        self.assertGreater(max(response.json()['heights']), min(response.json()['heights']))

    @override_settings(TERRITORIAL_PROCESSING_ENABLED=True, OPENTOPOGRAPHY_API_KEY='server-only-secret')
    @patch('apps.territorial.administration.territory_bbox', return_value=[-71.39, -32.63, -71.19, -32.43])
    def test_download_queues_existing_perimeter_without_credentials(self, bbox):
        response = self.client.post('/api/v1/territorial/admin/download/', {'demtype':'COP30'}, format='json')
        self.assertEqual(response.status_code, 202, response.data)
        self.assertEqual(response.data['parameters']['bbox'], bbox.return_value)
        self.assertNotIn('server-only-secret', json.dumps(response.data))

    def test_absent_perimeter_reports_error_instead_of_guessing(self):
        response = self.client.get('/api/v1/territorial/admin/')
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data['diagnostics']['bbox'])
        self.assertTrue(response.data['diagnostics']['boundary_error'])

    def test_processed_satellite_package_without_gis(self):
        from PIL import Image
        from .bundles import PRODUCTS
        from .terrain import artifact_path
        row = Dataset.objects.create(name='Satellite fixture', source='Test', kind='SATELLITE',
            resolution_m=20, checksum='b'*64, bbox=self.row.bbox, metadata={'width':2,'height':2,'products':sorted(PRODUCTS)})
        directory = artifact_path(f'datasets/{row.pk}')
        directory.mkdir(parents=True)
        for product in PRODUCTS: Image.new('RGBA', (2,2), (20,40,60,255)).save(directory / f'{product}.png')
        package = io.BytesIO()
        export_bundle(row, package)
        package.seek(0)
        with patch.dict('sys.modules', {'rasterio':None, 'numpy':None}):
            imported = import_bundle(package)
        self.assertTrue(imported.active)
        self.assertNotEqual(row.pk, imported.pk)
        response = self.client.get(f'/api/v1/territorial/imagery/{imported.pk}/NDVI/')
        self.assertEqual(response.status_code, 200)
        response.close()

    def test_invalid_manifest_is_a_validation_error(self):
        with self.assertRaises(ValueError):
            import_bundle(self.modified_package(lambda p: p.update({'manifest.json':b'[]'})))

    @override_settings(TERRITORIAL_PROCESSING_ENABLED=True)
    @patch('apps.territorial.extent.territory_bbox', return_value=[-71.32, -32.56, -71.26, -32.50])
    def test_geotiff_queue_worker_produces_inactive_version(self, bbox):
        import numpy as np
        import rasterio
        from rasterio.transform import from_bounds
        path = Path(self.directory.name) / 'fixture.tif'
        with rasterio.open(path, 'w', driver='GTiff', width=40, height=40, count=1, dtype='float32',
                           crs='EPSG:4326', transform=from_bounds(-71.34, -32.58, -71.24, -32.48, 40, 40)) as raster:
            raster.write(np.arange(1600, dtype='float32').reshape(40,40), 1)
        response = self.client.post('/api/v1/territorial/uploads/', {
            'file':SimpleUploadedFile('fixture.tif',path.read_bytes()), 'name':'Uploaded test', 'kind':'DEM',
            'resolution_m':30, 'vertical_datum':'Test datum'}, format='multipart')
        self.assertEqual(response.status_code, 202, response.data)
        job = AnalysisJob.objects.get(pk=response.data['id'])
        call_command('process_territorial_jobs', job=str(job.pk), stdout=io.StringIO())
        job.refresh_from_db()
        self.assertEqual(job.status, 'COMPLETED', job.error)
        self.assertIsNotNone(job.dataset_id)
        self.assertFalse(job.dataset.active)
        self.assertTrue(Path(self.directory.name, job.dataset.metadata['original_artifact']).is_file())
        self.row.refresh_from_db()
        self.assertTrue(self.row.active)

    @override_settings(OPENTOPOGRAPHY_API_KEY='secret-test-key')
    @patch('apps.territorial.management.commands.import_territorial_dem.Command.download', side_effect=OSError('https://provider/?API_Key=secret-test-key'))
    def test_download_failure_is_visible_without_leaking_secret(self, download):
        job = AnalysisJob.objects.create(kind='DOWNLOAD_DEM', created_by=self.user,
            parameters={'bbox':self.row.bbox,'demtype':'COP30','resolution_m':30})
        call_command('process_territorial_jobs', job=str(job.pk), stdout=io.StringIO())
        job.refresh_from_db()
        self.assertEqual(job.status, 'FAILED')
        self.assertIn('OpenTopography', job.error)
        self.assertNotIn('secret-test-key', job.error)
        self.assertIsNotNone(job.finished_at)

    @override_settings(TERRITORIAL_PROCESSING_ENABLED=True)
    @patch('apps.territorial.administration.territory_bbox', return_value=[-71.32, -32.56, -71.26, -32.50])
    def test_satellite_queues_perimeter_and_dates(self, bbox):
        response = self.client.post('/api/v1/territorial/admin/satellite/', {'start':'2025-01-01','end':'2025-01-30','clouds':20}, format='json')
        self.assertEqual(response.status_code, 202, response.data)
        self.assertEqual(response.data['parameters']['bbox'], bbox.return_value)
        self.assertEqual(response.data['kind'], 'SATELLITE')
