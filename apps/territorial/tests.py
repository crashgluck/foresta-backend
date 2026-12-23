import gzip
import json
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import numpy as np
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, SimpleTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.accounts.models import User
from apps.maps_app.models import ParcelMapGeometry
from apps.parcels.models import Parcel
from .hydrology import condition_dem, d8, normalized_difference, potential_volume, viewshed
from .models import AnalysisJob, Dataset, ProviderSnapshot
from .providers import cached, ProviderUnavailable
from .terrain import elevation


class NumericalTests(SimpleTestCase):
    def test_satellite_boa_offset_is_not_applied_twice(self):
        from .satellite import surface_reflectance
        asset = {'raster:bands':[{'scale':.0001,'offset':-.1}]}
        np.testing.assert_allclose(surface_reflectance(np.array([500.,1500.]),asset,offset_applied=True), [.05,.15])
        np.testing.assert_allclose(surface_reflectance(np.array([1500.,2500.]),asset), [.05,.15])

    def test_satellite_indices_exclude_negative_reflectance_without_clipping(self):
        from .satellite import usable_pixels, REQUIRED_BANDS
        bands = {key:np.full((2,2),.2) for key in REQUIRED_BANDS}
        bands['scl'] = np.array([[4.,5.],[9.,4.]])
        bands['red'][0,1] = -.19999
        bands['nir'][1,1] = np.nan
        valid = usable_pixels(bands)
        np.testing.assert_array_equal(valid, [[True,False],[False,False]])
        index = normalized_difference(bands['nir'],bands['red'],valid)
        self.assertEqual(index[0,0],0)
        self.assertEqual(int(np.isfinite(index).sum()),1)

    def test_satellite_selects_clear_pixels_over_foresta_instead_of_tile_cloud_rank(self):
        from .satellite import select_scene, REQUIRED_BANDS
        scenes = [{'id':name, 'cloud_cover':cloud, 'assets':{key:{'href':name} for key in REQUIRED_BANDS}}
            for name,cloud in [('low-global-cloud',20), ('clear-over-foresta',90)]]
        arrays = {'low-global-cloud': np.full((2,2),9.), 'clear-over-foresta':np.array([[4.,5.],[9.,10.]])}
        with patch('apps.territorial.satellite.read_band', side_effect=lambda asset,*args,**kwargs: arrays[asset['href']]) as read:
            scene,scl,diagnostics = select_scene(scenes, [], None, 2, 2)
        self.assertEqual(scene['id'], 'clear-over-foresta')
        self.assertEqual(diagnostics[1]['usable_percent_aoi'], 50)
        self.assertEqual(json.loads(json.dumps(diagnostics)), diagnostics)
        self.assertTrue(all(call.kwargs['categorical'] for call in read.call_args_list))

    def test_satellite_cloud_only_aoi_is_rejected_instead_of_unmasked(self):
        from .satellite import select_scene, REQUIRED_BANDS
        scenes = [{'id':'cloudy','cloud_cover':50,'assets':{key:{} for key in REQUIRED_BANDS}}]
        with patch('apps.territorial.satellite.read_band', return_value=np.array([[8.,9.],[10.,np.nan]])):
            with self.assertRaisesMessage(ValueError, '0% de píxeles SCL utilizables'):
                select_scene(scenes, [], None, 2, 2)

    def test_satellite_read_failure_is_not_reported_as_cloud_cover(self):
        from .satellite import select_scene, REQUIRED_BANDS
        from rasterio.errors import RasterioIOError
        scenes = [{'id':'unreadable','cloud_cover':50,'assets':{key:{} for key in REQUIRED_BANDS}}]
        with patch('apps.territorial.satellite.read_band', side_effect=RasterioIOError('test')):
            with self.assertRaisesMessage(ValueError, 'no se pudieron comprobar'):
                select_scene(scenes, [], None, 2, 2)

    def test_planar_slope_aspect_and_conservation(self):
        # z decreases one metre per 10-metre cell toward the south.
        dem = np.tile(np.arange(7, 0, -1)[:, None], (1, 7)).astype(float)
        result = d8(dem, 10)
        np.testing.assert_allclose(result['slope_deg'], np.degrees(np.arctan(.1)))
        np.testing.assert_allclose(result['aspect_deg'], 180)
        self.assertEqual(result['direction'][3, 3], 5)  # S
        self.assertEqual(result['outlet_total_cells'], dem.size)

    def test_pit_filling_and_flat_drainage_are_acyclic(self):
        dem = np.full((9, 9), 10.)
        dem[4, 4] = 1
        filled, _, _ = condition_dem(dem)
        self.assertEqual(filled[4, 4], 10)
        result = d8(dem, 30)
        self.assertEqual(result['outlet_total_cells'], 81)
        self.assertTrue(np.isnan(result['aspect_deg'][0, 0]))

    def test_volume_units_no_discharge(self):
        self.assertEqual(potential_volume(100, 900, 50, .4), 1800)
        self.assertEqual(potential_volume(100, 900, 0, .4), 0)
        with self.assertRaises(ValueError): potential_volume(1, 900, 10, 2)

    def test_original_terrain_never_routes_uphill_out_of_a_pit(self):
        dem = np.full((9, 9), 10.)
        dem[4, 4] = 1
        result = d8(dem, 30, preserve_depressions=True)
        self.assertEqual(result['downstream'][4 * 9 + 4], -1)
        down = result['downstream']
        cells = np.flatnonzero(down >= 0)
        self.assertTrue(np.all(dem.ravel()[down[cells]] <= dem.ravel()[cells]))
        self.assertEqual(result['outlet_total_cells'], dem.size)

    def test_mapped_lake_is_terminal_and_does_not_attract_other_basin(self):
        # Two valleys separated by a high ridge. Only the left one drains to the lake.
        dem = np.tile(np.array([7, 6, 5, 20, 5, 6, 7.]), (7, 1))
        dem += np.abs(np.arange(7) - 3)[:, None]
        lake = np.zeros_like(dem, dtype=bool)
        lake[3, 2] = True
        result = d8(dem, 30, sinks=lake, preserve_depressions=True)
        basin = result['basin']
        self.assertEqual(result['downstream'][3 * 7 + 2], -1)
        self.assertEqual(basin[2, 1], 3 * 7 + 2)
        self.assertNotEqual(basin[2, 5], 3 * 7 + 2)
        self.assertEqual(result['outlet_total_cells'], dem.size)

    def test_subnanometre_pit_cannot_create_a_flat_routing_cycle(self):
        dem = np.full((7, 7), 10.)
        dem[3, 3] -= 1e-10
        result = d8(dem, 30, preserve_depressions=True)
        self.assertEqual(result['downstream'][3 * 7 + 3], -1)
        self.assertEqual(result['outlet_total_cells'], dem.size)

    def test_visibility_flat_surface_and_ridge_shadow(self):
        dem = np.zeros((15, 15))
        clear = viewshed(dem, (7, 2), 30, height_m=10, radius_m=400)
        self.assertEqual(clear[7, 12], 1)
        dem[:, 7] = 100
        hidden = viewshed(dem, (7, 2), 30, height_m=10, radius_m=400)
        self.assertEqual(hidden[7, 6], 1)
        self.assertEqual(hidden[7, 12], 0)
        directional = viewshed(np.zeros((15, 15)), (7, 7), 30, heading_deg=90, fov_deg=90)
        self.assertEqual(directional[7, 12], 1)
        self.assertEqual(directional[7, 2], 255)

    def test_ndvi_masking_and_zero_denominator(self):
        result = normalized_difference(np.array([.8, 0, .8]), np.array([.2, 0, .2]), np.array([True, True, False]))
        self.assertAlmostEqual(result[0], .6)
        self.assertTrue(np.isnan(result[1]) and np.isnan(result[2]))

    def test_heightmap_bilinear_and_no_fabricated_outside_coverage(self):
        grid = {'bbox': [0, 0, 1, 1], 'width': 2, 'height': 2, 'values': [10, 20, 30, 40]}
        self.assertEqual(elevation(grid, .5, .5), 25)
        self.assertIsNone(elevation(grid, 2, 2))


class TerritorialAPITests(TestCase):
    def test_satellite_empty_result_distinguishes_clouds_from_missing_acquisitions(self):
        from .providers import satellite_search
        features = [{'id':str(i), 'properties':{'datetime':'2026-12-10T12:00:00Z', 'eo:cloud_cover':cloud}}
            for i,cloud in enumerate([95.05,100,None])]
        cache.clear()
        with patch('apps.territorial.providers.request_json', return_value={'features':features}):
            result = satellite_search('2026-12-01','2026-12-12',25)['data']
            self.assertEqual(result['empty_reason'], 'cloud_filter')
            self.assertEqual(result['candidate_count'], 3)
            self.assertEqual(result['minimum_cloud_cover'], 95.05)
            self.assertEqual(result['unknown_cloud_count'], 1)
            self.assertEqual(len(satellite_search('2026-12-01','2026-12-12',100)['data']['scenes']), 2)
        with patch('apps.territorial.providers.request_json', return_value={'features':[]}):
            self.assertEqual(satellite_search('2026-11-01','2026-11-10',25)['data']['empty_reason'], 'date_range')

    def setUp(self):
        cache.clear()
        self.operator = User.objects.create_user(email='operator@example.invalid', password='test-only', role='OPERADOR')
        self.reader = User.objects.create_user(email='reader@example.invalid', password='test-only', role='CONSULTA')
        self.client = APIClient()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        override = override_settings(TERRITORIAL_DATA_ROOT=self.temp.name)
        override.enable(); self.addCleanup(override.disable)
        root = Path(self.temp.name)
        with gzip.open(root / 'test.json.gz', 'wt') as handle:
            json.dump({'bbox': [-71.35, -32.6, -71.2, -32.45], 'width': 9, 'height': 9,
                'values': np.tile(np.arange(9, 0, -1)[:, None], (1, 9)).ravel().tolist()}, handle)
        self.dem = Dataset.objects.create(name='SYNTHETIC TEST GRID', kind='DEM', source='UNIT TEST ONLY',
            artifact='test.json.gz', bbox=[-71.35, -32.6, -71.2, -32.45], resolution_m=100,
            checksum='a' * 64, vertical_datum='test')

    def auth(self, user=None):
        self.client.force_authenticate(user or self.operator)

    def test_fire_context_uses_valid_ndvi_and_retains_unknown_cells(self):
        from .fire_context import build_context
        from .terrain import artifact_path
        bbox=[-71.29,-32.54,-71.289,-32.539]
        satellite=Dataset.objects.create(kind='SATELLITE',name='TEST ONLY',source='SYNTHETIC')
        path=artifact_path(f'datasets/{satellite.pk}/indices.npz');path.parent.mkdir(parents=True)
        np.savez_compressed(path,NDVI=np.array([[.6,.3],[.1,np.nan]]),bbox=np.array(bbox))
        with patch('apps.territorial.water.water_features',return_value=[]):
            data=build_context(self.dem,satellite,bbox=bbox)
        self.assertEqual((data['rows'],data['cols']),(2,2))
        self.assertEqual(data['classes'],[3,2,4,0])
        self.assertTrue(all(z is not None for z in data['elevations']))
        self.assertTrue(data['draft'])
        json.dumps(data,allow_nan=False)

    def test_fire_context_is_authenticated_read_only_and_water_stays_distinct(self):
        from .fire_context import build_context
        bbox=[-71.29,-32.54,-71.289,-32.539]
        ring=[[-71.29,-32.54],[-71.289,-32.54],[-71.289,-32.539],[-71.29,-32.539],[-71.29,-32.54]]
        water=[{'geometry':{'type':'Polygon','coordinates':[ring]}}]
        with patch('apps.territorial.water.water_features',return_value=water):
            data=build_context(self.dem,bbox=bbox)
        self.assertEqual(data['classes'],[1]*4)
        url=f'/api/v1/territorial/fire-context/?dem={self.dem.pk}'
        self.assertEqual(self.client.get(url).status_code,401)
        self.auth(self.reader)
        with patch('apps.territorial.fire_context.build_context',return_value=data):
            self.assertEqual(self.client.get(url).status_code,200)
        self.assertEqual(self.client.post(url,{},format='json').status_code,403)

    def test_satellite_native_grids_preserve_fine_detail_and_product_metadata(self):
        from PIL import Image
        from .satellite import run_satellite, REQUIRED_BANDS
        from .terrain import artifact_path
        job = AnalysisJob.objects.create(kind='SATELLITE', created_by=self.operator,
            parameters={'start':'2025-01-27','end':'2025-01-27','bbox':[-71.29,-32.54,-71.289,-32.539]})
        scene = {'id':'SYNTHETIC NATIVE GRID TEST','datetime':'2025-01-27T12:00:00Z','cloud_cover':5,
            'properties':{},'assets':{key:{'href':key} for key in REQUIRED_BANDS}}
        requests = []
        def band(asset,bbox,transform,width,height,**kwargs):
            key = asset['href']; requests.append((key,width,height,kwargs.get('categorical',False)))
            array = np.full((height,width), 4 if key=='scl' else .2, dtype='float32')
            if key=='scl': array[0,0]=9
            if key=='nir': array[:,1::2]=.6
            return array
        with patch('apps.territorial.providers.satellite_search', return_value={'data':{'scenes':[scene]}}), \
                patch('apps.territorial.satellite.read_band', side_effect=band):
            result = run_satellite(job)
        job.refresh_from_db(); metadata=job.dataset.metadata
        fine=metadata['product_metadata']['NDVI']; coarse=metadata['product_metadata']['NDMI']
        self.assertEqual(fine['resolution_m'],10)
        self.assertEqual(coarse['resolution_m'],20)
        self.assertEqual((fine['width'],fine['height']),(coarse['width']*2,coarse['height']*2))
        for product in ['TRUE_COLOR','FALSE_COLOR','NDVI','NDMI','NBR']:
            with Image.open(artifact_path(f'datasets/{job.dataset_id}/{product}.png')) as image:
                info=metadata['product_metadata'][product]
                self.assertEqual(image.size,(info['width'],info['height']))
                self.assertEqual(image.getpixel((0,0))[3],0)
        arrays=np.load(artifact_path(f'datasets/{job.dataset_id}/indices.npz'))
        self.assertTrue(np.isnan(arrays['NDVI'][:2,:2]).all())
        np.testing.assert_allclose(arrays['NDVI'][2,::2],0,atol=1e-6)
        np.testing.assert_allclose(arrays['NDVI'][2,1::2],.5,atol=1e-6)
        for key,w,h,categorical in requests:
            self.assertEqual(w, coarse['width'] if key in ['scl','swir16','swir22'] else fine['width'])
            self.assertEqual(categorical,key=='scl')
        json.dumps(result)

    def test_satellite_job_dates_persist_deduplicate_and_reach_worker_as_iso_strings(self):
        self.auth()
        body = {'kind':'SATELLITE', 'parameters':{'start':'2025-01-27', 'end':'2025-01-27',
            'clouds':25, 'source':'earthsearch'}}
        first = self.client.post('/api/v1/territorial/jobs/', body, format='json')
        self.assertEqual(first.status_code, 202)
        job = AnalysisJob.objects.get(pk=first.data['id'])
        self.assertIsNone(job.dataset_id)
        self.assertEqual(job.parameters['start'], '2025-01-27')
        self.assertEqual(job.parameters['end'], '2025-01-27')
        self.assertEqual(self.client.post('/api/v1/territorial/jobs/', body, format='json').data['id'], first.data['id'])
        # This verifies queue dispatch, not a remote COG download.
        with patch('apps.territorial.satellite.run_satellite', return_value={'test_only':True}) as run:
            call_command('process_territorial_jobs', job=str(job.pk), verbosity=0)
            self.assertEqual(run.call_args.args[0].parameters['start'], '2025-01-27')
        job.refresh_from_db()
        self.assertEqual(job.status, 'COMPLETED')
        self.assertEqual(self.client.post('/api/v1/territorial/jobs/', body, format='json').data['id'], first.data['id'])

    def test_satellite_job_invalid_dates_return_validation_error(self):
        self.auth()
        for start,end in [('2025-99-01','2025-01-01'), ('2025-01-27','2025-01-01')]:
            response = self.client.post('/api/v1/territorial/jobs/',
                {'kind':'SATELLITE','parameters':{'start':start,'end':end}}, format='json')
            self.assertEqual(response.status_code, 400)
        self.assertFalse(AnalysisJob.objects.filter(kind='SATELLITE').exists())

    def test_unauthenticated_all_endpoints_protected(self):
        for endpoint in ['manifest/', 'layers/parcels/', 'weather/', 'preferences/', 'jobs/', 'scenarios/']:
            self.assertEqual(self.client.get('/api/v1/territorial/' + endpoint).status_code, 401)

    def test_legacy_parcels_geojson_privacy_and_etag(self):
        parcel = Parcel.objects.create(codigo_parcela='QA-1', observaciones_generales='PRIVATE')
        ParcelMapGeometry.objects.create(parcela=parcel, coordinates=[{'lat': -32.54, 'lng': -71.29},
            {'lat': -32.54, 'lng': -71.28}, {'lat': -32.53, 'lng': -71.28}])
        self.auth()
        response = self.client.get('/api/v1/territorial/layers/parcels/')
        f = response.json()['features'][0]
        self.assertEqual(f['geometry']['coordinates'][0][0], [-71.29, -32.54])
        self.assertEqual(f['geometry']['coordinates'][0][-1], [-71.29, -32.54])
        self.assertNotIn('PRIVATE', response.content.decode())
        self.assertNotIn('observaciones_generales', f['properties'])
        self.assertEqual(self.client.get('/api/v1/territorial/layers/parcels/', HTTP_IF_NONE_MATCH=response['ETag']).status_code, 304)

    def test_reader_cannot_create_jobs_but_can_save_own_preferences(self):
        self.auth(self.reader)
        self.assertEqual(self.client.post('/api/v1/territorial/jobs/', {}, format='json').status_code, 403)
        result = self.client.put('/api/v1/territorial/preferences/', {'layers': {'parcels': {'visible': True, 'opacity': .5}}, 'mode': '2D', 'exaggeration': 2}, format='json')
        self.assertEqual(result.status_code, 200)
        self.auth()
        self.assertEqual(self.client.get('/api/v1/territorial/preferences/').data['layers'], {})

    def test_parameters_reject_nan_invalid_ranges_and_dates(self):
        self.auth()
        for parameters in [{'rainfall_mm': -1}, {'runoff_coefficient': 2}, {'rainfall_mm': 'NaN'}]:
            r = self.client.post('/api/v1/territorial/jobs/', {'kind': 'HYDROLOGY', 'dataset': str(self.dem.pk), 'parameters': parameters}, format='json')
            self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.get('/api/v1/territorial/weather/?latitude=0&longitude=0').status_code, 400)
        self.assertEqual(self.client.get('/api/v1/territorial/satellite/?start=2020-01-01&end=2026-01-01').status_code, 400)

    def test_job_dedup_owner_isolation_and_cancellation(self):
        self.auth()
        body = {'kind': 'HYDROLOGY', 'dataset': str(self.dem.pk), 'parameters': {'rainfall_mm': 25}}
        first = self.client.post('/api/v1/territorial/jobs/', body, format='json')
        self.assertEqual(first.status_code, 202)
        second = self.client.post('/api/v1/territorial/jobs/', body, format='json')
        self.assertEqual(first.data['id'], second.data['id'])
        self.auth(self.reader)
        self.assertEqual(self.client.get(f'/api/v1/territorial/jobs/{first.data["id"]}/').status_code, 404)
        self.auth()
        cancelled = self.client.post(f'/api/v1/territorial/jobs/{first.data["id"]}/cancel/', {})
        self.assertEqual(cancelled.data['status'], 'CANCELLED')
        call_command('process_territorial_jobs', verbosity=0)
        self.assertEqual(AnalysisJob.objects.get(pk=first.data['id']).status, 'CANCELLED')

    def test_authenticated_tile_bounds_and_no_artifact_paths_in_manifest(self):
        self.auth()
        r = self.client.get(f'/api/v1/territorial/terrain/{self.dem.pk}/0/0/0/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()['heights']), 1089)
        self.assertEqual(self.client.get(f'/api/v1/territorial/terrain/{self.dem.pk}/9/0/0/').status_code, 404)
        self.assertNotIn('artifact', self.client.get('/api/v1/territorial/manifest/').data['datasets'][0])

    def test_old_filled_dem_hydrology_is_not_reused(self):
        self.auth()
        from .serializers import HydrologyParameters
        parameters = HydrologyParameters(data={})
        parameters.is_valid(raise_exception=True)
        old = AnalysisJob.objects.create(created_by=self.operator, kind='HYDROLOGY', dataset=self.dem,
            status='COMPLETED', parameters=parameters.validated_data, result={'hydrology_products_version': 4})
        response = self.client.post('/api/v1/territorial/jobs/',
            {'kind': 'HYDROLOGY', 'dataset': str(self.dem.pk), 'parameters': {}}, format='json')
        self.assertEqual(response.status_code, 202)
        self.assertNotEqual(response.data['id'], str(old.pk))

    def test_water_import_requires_source_and_rasterizes_true_polygon(self):
        from django.core.management.base import CommandError
        from rasterio.transform import from_bounds
        from shapely.geometry import Polygon, mapping
        from shapely.ops import transform
        from pyproj import Transformer
        from .water import water_features, water_mask
        project = Transformer.from_crs('EPSG:32719', 'EPSG:4326', always_xy=True).transform
        geometry = mapping(transform(project, Polygon([(300010,6400010),(300030,6400010),
            (300030,6400030),(300010,6400030)])))
        file = Path(self.temp.name) / 'water.geojson'
        file.write_text(json.dumps({'type':'FeatureCollection','features':[
            {'type':'Feature','geometry':geometry,'properties':{'name':'TEST WATER'}}]}), encoding='utf-8')
        with self.assertRaises(CommandError):
            call_command('import_territorial_water', file=str(file), verbosity=0)
        call_command('import_territorial_water', file=str(file), source='SYNTHETIC TEST ONLY', verbosity=0)
        mask = water_mask(water_features(), (5,5), from_bounds(300000,6400000,300050,6400050,5,5))
        self.assertEqual(int((mask>0).sum()), 4)
        self.assertFalse(water_features()[0]['properties']['verified_in_field'])

    def test_water_catalogue_change_invalidates_completed_hydrology(self):
        from .processing import save_json
        from .water import water_signature
        from .serializers import HydrologyParameters
        self.auth()
        parameters = HydrologyParameters(data={})
        parameters.is_valid(raise_exception=True)
        job = AnalysisJob.objects.create(created_by=self.operator, kind='HYDROLOGY', dataset=self.dem,
            status='COMPLETED', parameters=parameters.validated_data,
            result={'hydrology_products_version': 6, 'water_signature': water_signature()})
        save_json(f'jobs/{job.pk}/result.json.gz', {'layers': {}})
        body = {'kind':'HYDROLOGY', 'dataset':str(self.dem.pk), 'parameters':{}}
        self.assertEqual(self.client.post('/api/v1/territorial/jobs/', body, format='json').data['id'], str(job.pk))
        Dataset.objects.create(name='TEST WATER', kind='VECTOR', source='TEST ONLY',
            metadata={'semantic_type':'waterbodies'}, checksum='f'*64)
        response = self.client.post('/api/v1/territorial/jobs/', body, format='json')
        self.assertEqual(response.status_code, 202)
        self.assertNotEqual(response.data['id'], str(job.pk))

    def test_missing_hydrology_artifact_queues_a_new_job(self):
        from .serializers import HydrologyParameters
        from .water import water_signature

        self.auth()
        parameters = HydrologyParameters(data={})
        parameters.is_valid(raise_exception=True)
        previous = AnalysisJob.objects.create(
            created_by=self.operator, kind='HYDROLOGY', dataset=self.dem,
            status='COMPLETED', parameters=parameters.validated_data,
            result={'hydrology_products_version': 6, 'water_signature': water_signature()},
        )
        body = {'kind': 'HYDROLOGY', 'dataset': str(self.dem.pk), 'parameters': {}}
        response = self.client.post('/api/v1/territorial/jobs/', body, format='json')
        self.assertEqual(response.status_code, 202)
        self.assertNotEqual(response.data['id'], str(previous.pk))
        self.assertEqual(response.data['status'], 'PENDING')

    def test_provider_persistence_and_stale_with_timestamp(self):
        value = cached('unit', {'x': 1}, lambda: {'hourly': [1, 2]}, 10)
        self.assertFalse(value['stale'])
        with patch('apps.territorial.providers.request_json', side_effect=AssertionError('No network')):
            self.assertEqual(cached('unit', {'x': 1}, lambda: self.fail('Cache miss'), 10)['data'], {'hourly': [1, 2]})
        ProviderSnapshot.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        def failed(): raise ProviderUnavailable()
        stale = cached('unit', {'x': 1}, failed, 10)
        self.assertTrue(stale['stale']); self.assertEqual(stale['fetched_at'], value['fetched_at'])

    @override_settings(OPEN_METEO_MODE='disabled')
    def test_weather_license_gate_never_calls_provider(self):
        self.auth()
        with patch('apps.territorial.providers.request_json') as mock:
            r = self.client.get('/api/v1/territorial/weather/?latitude=-32.54&longitude=-71.29')
        self.assertEqual(r.status_code, 503); mock.assert_not_called()

    @override_settings(OPEN_METEO_MODE='noncommercial')
    def test_weather_extended_forecast_and_historical_variables(self):
        from urllib.parse import urlparse, parse_qs
        from .providers import weather, HOURLY, FORECAST_HOURLY
        urls = []
        def response(url):
            urls.append(parse_qs(urlparse(url).query))
            names = urls[-1]['hourly'][0].split(',')
            return {'hourly': {'time':['2026-12-12T12:00'], **{key:[1.] for key in names}}}
        with patch('apps.territorial.providers.request_json', side_effect=response):
            data = weather(-32.5666, -71.2759)
            self.assertEqual(set(data['data']['hourly']) - {'time'}, set(FORECAST_HOURLY))
            self.assertEqual(urls[-1]['latitude'], ['-32.5666'])
            self.assertNotIn('wind_speed_180m', urls[-1]['current'][0])
            weather(-32.5666, -71.2759, '2026-01-01', '2026-01-02')
            self.assertEqual(set(urls[-1]['hourly'][0].split(',')), set(HOURLY))

    @override_settings(OPEN_METEO_MODE='noncommercial')
    def test_weather_incomplete_series_is_rejected(self):
        from .providers import weather
        with patch('apps.territorial.providers.request_json', return_value={'hourly':{'time':['2026-12-12T12:00']}}):
            with self.assertRaises(ProviderUnavailable): weather(-32.5666, -71.2759)

    def test_geojson_upload_validated_and_served_privately(self):
        from .terrain import artifact_path

        self.auth()
        value = {'type': 'FeatureCollection', 'features': [{'type': 'Feature',
            'geometry': {'type': 'Point', 'coordinates': [-71.29, -32.54]},
            'properties': {'name': 'TEST ONLY', 'owner_email': 'PRIVATE', 'html': '<script>alert(1)</script>'}}]}
        file = SimpleUploadedFile('test.geojson', json.dumps(value).encode(), content_type='application/geo+json')
        response = self.client.post('/api/v1/territorial/uploads/', {'name': 'TEST ONLY', 'kind': 'VECTOR', 'file': file}, format='multipart')
        self.assertEqual(response.status_code, 201)
        data = self.client.get(f'/api/v1/territorial/vectors/{response.data["dataset_id"]}/').json()
        self.assertEqual(data['features'][0]['properties'], {'name': 'TEST ONLY'})
        dataset_id = response.data['dataset_id']
        row = Dataset.objects.get(pk=dataset_id)
        artifact_path(row.artifact).unlink()
        vector_url = f'/api/v1/territorial/vectors/{dataset_id}/'
        self.assertEqual(self.client.get(vector_url).status_code, 404)
        file = SimpleUploadedFile('test.geojson', json.dumps(value).encode(), content_type='application/geo+json')
        retried = self.client.post('/api/v1/territorial/uploads/', {'name': 'TEST ONLY', 'kind': 'VECTOR', 'file': file}, format='multipart')
        self.assertEqual(retried.status_code, 201)
        self.assertEqual(retried.data['dataset_id'], dataset_id)
        self.assertEqual(self.client.get(vector_url).json(), data)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(f'/api/v1/territorial/vectors/{response.data["dataset_id"]}/').status_code, 401)

    def test_fake_tiff_and_foreign_crs_uploads_rejected(self):
        self.auth()
        file = SimpleUploadedFile('fake.tif', b'<script>not a tiff</script>')
        self.assertEqual(self.client.post('/api/v1/territorial/uploads/', {'name': 'bad', 'kind': 'DEM', 'file': file}, format='multipart').status_code, 400)
        file = SimpleUploadedFile('bad.geojson', json.dumps({'type': 'FeatureCollection', 'crs': {'name': 'EPSG:32719'}, 'features': []}).encode())
        self.assertEqual(self.client.post('/api/v1/territorial/uploads/', {'name': 'bad', 'kind': 'VECTOR', 'file': file}, format='multipart').status_code, 400)

    def test_profile_real_units_and_missing_coverage(self):
        self.auth()
        response = self.client.post('/api/v1/territorial/profile/', {'dataset': str(self.dem.pk),
            'points': [[-71.29, -32.54], [-71.28, -32.54]], 'samples': 3}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertGreater(response.data['distance_m'], 900)
        self.assertLess(response.data['distance_m'], 1000)
        self.assertEqual(len(response.data['samples']), 3)

    def test_viewshed_rejects_out_of_bounds_and_too_many_observers(self):
        self.auth()
        for observers in [[{'position': [0, 0]}], [{'position': [-71.29, -32.54]}] * 5]:
            response = self.client.post('/api/v1/territorial/jobs/', {'kind': 'VIEWSHED', 'dataset': str(self.dem.pk),
                'parameters': {'observers': observers}}, format='json')
            self.assertEqual(response.status_code, 400)

    def test_routing_refuses_missing_verified_network(self):
        from .routing import plan_routes
        with self.assertRaisesMessage(ValueError, 'No hay caminos reales verificados'):
            plan_routes({'resources': [{'name': 'TEST ALJIBE', 'position': [-71.29, -32.54], 'vehicle_type': 'ALJIBE', 'speed_kmh': 15}],
                'destination': [-71.28, -32.54]}, self.dem)

    def test_scenario_validation_and_owner_isolation(self):
        self.auth()
        response = self.client.post('/api/v1/territorial/scenarios/', {'name': 'TEST ONLY', 'configuration': {
            'resources': [{'name': 'TEST', 'vehicle_type': 'RONDA', 'position': [-71.29, -32.54], 'speed_kmh': 15}],
            'destination': [-71.28, -32.54]}}, format='json')
        self.assertEqual(response.status_code, 201)
        self.auth(self.reader)
        self.assertEqual(self.client.get('/api/v1/territorial/scenarios/').data['count'], 0)
        self.assertEqual(self.client.delete(f'/api/v1/territorial/scenarios/{response.data["id"]}/').status_code, 403)

    def test_raster_crop_keeps_interpolation_margin_without_nodata(self):
        import rasterio
        from rasterio.transform import from_bounds
        from .processing import ingest_raster
        source = Path(self.temp.name) / 'source.tif'
        values = np.arange(10000, dtype='float32').reshape(100, 100) / 100
        with rasterio.open(source, 'w', driver='GTiff', width=100, height=100, count=1,
                dtype='float32', crs='EPSG:4326', transform=from_bounds(-71.35, -32.6, -71.2, -32.45, 100, 100)) as handle:
            handle.write(values, 1)
        row = ingest_raster(str(source), name='TEST crop only', bbox=[-71.32, -32.57, -71.25, -32.49])
        from .terrain import grid_for
        self.assertTrue(np.isfinite(grid_for(row)['values']).all())
        self.assertTrue((Path(self.temp.name) / f'datasets/{row.pk}/HILLSHADE.png').is_file())
