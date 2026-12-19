"""Synthetic fixtures live only in tests, never in the operational inventory."""
from copy import deepcopy
from types import SimpleNamespace

from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from apps.accounts.models import User
from apps.brifo.models import Sector
from apps.geo_operations.models import GeoAsset, GeoAssetCategory, GeoAssetChangeLog
from apps.geo_operations.electrical import simulate_impact


def row(pk, kind='POLE', **profile):
    return SimpleNamespace(pk=pk, title=f'Test {pk}', is_active=True, operational_status='ACTIVE',
        geometry={'type': 'Point', 'coordinates': [-71.28, -32.53]}, properties={'electrical': {
            'kind': kind, 'connection_status': 'CLOSED', 'validation': 'VERIFIED',
            'source': 'Synthetic test', 'information_date': '2026-12-15', **profile}})


class TopologyTests(SimpleTestCase):
    def setUp(self):
        self.source = row(1, 'SOURCE')
        self.pole = row(2, supplied_assets=[5], supplied_sectors=[10])
        self.segment = row(3, 'SEGMENT', start_node=1, end_node=2)
        self.load = row(5, 'UNKNOWN')
        self.load.properties = {}
        self.sector = SimpleNamespace(pk=10, name='Test sector', geometry=None)
        self.rows = [self.source, self.pole, self.segment, self.load]

    def result(self, rows=None, cut=3):
        return simulate_impact(rows or self.rows, [self.sector], cut)

    def status(self, result, pk, record_type='asset'):
        return next(r['status'] for r in result['results'] if r['id'] == pk and r['record_type'] == record_type)

    def test_simple_branch_and_sector(self):
        result = self.result()
        self.assertEqual(self.status(result, 5), 'POTENTIAL')
        self.assertEqual(self.status(result, 10, 'sector'), 'POTENTIAL')
        self.assertEqual(self.status(result, 1), 'CONNECTED')

    def test_pole_interruption(self):
        self.assertEqual(self.status(self.result(cut=2), 5), 'POTENTIAL')

    def test_alternative_validated_source(self):
        other = row(6, 'SOURCE')
        tie = row(7, 'SEGMENT', start_node=6, end_node=2)
        result = self.result(self.rows + [other, tie])
        self.assertEqual(self.status(result, 5), 'ALTERNATIVE')
        self.assertEqual(self.status(result, 10, 'sector'), 'ALTERNATIVE')

    def test_unvalidated_alternative_is_unknown(self):
        other = row(6, 'SOURCE')
        tie = row(7, 'SEGMENT', start_node=6, end_node=2, validation='PROPOSED')
        self.assertEqual(self.status(self.result(self.rows + [other, tie]), 5), 'UNKNOWN')

    def test_validated_open_alternative_does_not_supply(self):
        tie = row(7, 'SEGMENT', start_node=6, end_node=2, connection_status='OPEN')
        self.assertEqual(self.status(self.result(self.rows + [row(6, 'SOURCE'), tie]), 5), 'POTENTIAL')

    def test_unknown_switch_is_not_assumed_closed(self):
        self.segment.properties['electrical']['connection_status'] = 'UNKNOWN'
        self.assertEqual(self.status(self.result(), 5), 'UNKNOWN')

    def test_unresolved_terminal_can_hide_an_alternative(self):
        dangling = row(7, 'SEGMENT', start_node=2, end_node=None)
        result = self.result(self.rows + [dangling])
        self.assertEqual(self.status(result, 5), 'UNKNOWN')
        self.assertTrue(any('end_node' in i['reason'] for i in result['issues']))

    def test_disconnected_inventory_and_missing_sources(self):
        result = self.result([self.pole, self.segment, self.load])
        self.assertEqual(self.status(result, 5), 'UNKNOWN')
        self.assertTrue(any('fuentes' in i['reason'] for i in result['issues']))

    def test_nearby_points_same_sector_do_not_connect(self):
        isolated = row(9, supplied_assets=[5])
        for a in self.rows + [isolated]:
            a.properties['located_sector'] = 10
            if a.properties.get('electrical'):
                a.properties['electrical']['circuit'] = 'SAME-CIRCUIT'
        self.pole.properties['electrical']['supplied_assets'] = []
        self.assertEqual(self.status(self.result(self.rows + [isolated]), 5), 'UNKNOWN')

    def test_backup_does_not_automatically_supply(self):
        backup = row(6, 'BACKUP', supplied_assets=[5])
        result = self.result(self.rows + [backup])
        # A backup with no recorded grid connection cannot guarantee continued supply.
        self.assertNotEqual(self.status(result, 5), 'ALTERNATIVE')
        self.assertNotEqual(self.status(result, 5), 'CONNECTED')

    def test_load_attached_to_interior_of_cut_segment_is_unknown(self):
        self.segment.properties['electrical']['supplied_assets'] = [5]
        self.pole.properties['electrical']['supplied_assets'] = []
        self.assertEqual(self.status(self.result(), 5), 'UNKNOWN')

    def test_simulation_and_reset_never_mutate_inventory(self):
        snapshot = deepcopy([r.__dict__ for r in self.rows])
        self.result()
        self.result(cut=2)
        self.assertEqual([r.__dict__ for r in self.rows], snapshot)


class ElectricalApiTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.reader = User.objects.create_user(email='electrical-reader@example.invalid', role='CONSULTA')
        cls.operator = User.objects.create_user(email='electrical-operator@example.invalid', role='OPERADOR')
        cls.category = GeoAssetCategory.objects.create(name='Test electrical', slug='test-electrical', service_type='ELECTRIC', geometry_type='ANY')
        cls.sector = Sector.objects.create(code='TEST-E', name='Test sector')
        cls.source = GeoAsset.objects.create(title='Test source', category=cls.category, geometry_type='POINT',
            geometry={'type': 'Point', 'coordinates': [-71.28, -32.53]}, properties=row(1, 'SOURCE').properties)

    def setUp(self):
        self.client.force_authenticate(self.operator)

    def payload(self, **overrides):
        return {'title': 'Test pole', 'category': self.category.pk,
                'geometry': {'type': 'Point', 'coordinates': [-71.279, -32.53]}, **overrides}

    def test_shared_inventory_roundtrip_and_filters(self):
        profile = row(2, supplied_sectors=[self.sector.pk]).properties
        response = self.client.post('/api/v1/geo/assets/', self.payload(code='E-TEST', properties={**profile, 'located_sector': self.sector.pk}), format='json')
        self.assertEqual(response.status_code, 201, response.data)
        pk = response.data['id']
        for url in ['/api/v1/geo/assets/map/?search=E-TEST&service_type=ELECTRIC&operational_status=ACTIVE&task_status=PENDING', '/api/v1/geo/assets/map/?categories=test-electrical&search=E-TEST']:
            self.assertEqual([r['id'] for r in self.client.get(url).data], [pk])
        updated = self.client.patch(f'/api/v1/geo/assets/{pk}/', {'title': 'Updated from either screen'}, format='json')
        self.assertEqual(updated.status_code, 200, updated.data)
        mapped = self.client.get('/api/v1/geo/assets/map/?search=E-TEST').data[0]
        self.assertEqual(mapped['title'], 'Updated from either screen')
        self.assertEqual(mapped['properties']['located_sector'], self.sector.pk)
        self.assertEqual(self.client.get('/api/v1/geo/assets/map/?search=does-not-exist').data, [])

    def test_rejects_missing_references_and_geometry_mismatch(self):
        for profile in [row(2, 'SEGMENT', start_node=999999).properties, row(2, supplied_sectors=[999999]).properties]:
            response = self.client.post('/api/v1/geo/assets/', self.payload(properties=profile), format='json')
            self.assertEqual(response.status_code, 400, response.data)

    def test_requires_evidence_for_verified_data(self):
        p = row(2).properties
        p['electrical']['source'] = ''
        self.assertEqual(self.client.post('/api/v1/geo/assets/', self.payload(properties=p), format='json').status_code, 400)

    def test_rejects_invalid_properties(self):
        self.assertEqual(self.client.post('/api/v1/geo/assets/', self.payload(properties=[]), format='json').status_code, 400)

    def test_electrical_profile_with_malformed_geometry_returns_validation_error(self):
        for geometry in [[], 3, {'coordinates': []}]:
            response = self.client.post('/api/v1/geo/assets/', self.payload(geometry=geometry, properties=row(2).properties), format='json')
            self.assertEqual(response.status_code, 400, response.data)

    def test_reader_can_simulate_but_cannot_edit(self):
        self.client.force_authenticate(self.reader)
        before = list(GeoAsset.objects.values())
        logs = GeoAssetChangeLog.objects.count()
        from apps.operations.models import OperationTask
        tasks = OperationTask.objects.count()
        from apps.brifo.models import Incident
        incidents = Incident.objects.count()
        response = self.client.get(f'/api/v1/geo/assets/electrical-impact/?cut={self.source.pk}&search=not-an-inventory-filter')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(response.data['simulation'])
        self.assertEqual(list(GeoAsset.objects.values()), before)
        self.assertEqual(GeoAssetChangeLog.objects.count(), logs)
        self.assertEqual(OperationTask.objects.count(), tasks)
        self.assertEqual(Incident.objects.count(), incidents)
        self.assertEqual(self.client.patch(f'/api/v1/geo/assets/{self.source.pk}/', {'title': 'Forbidden'}, format='json').status_code, 403)
        self.assertEqual(self.client.get('/api/v1/geo/assets/sectors/').status_code, 200)
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(f'/api/v1/geo/assets/electrical-impact/?cut={self.source.pk}').status_code, [401, 403])

    def test_invalid_or_non_electrical_cut(self):
        for cut in ['bad', '999999', '']:
            self.assertEqual(self.client.get('/api/v1/geo/assets/electrical-impact/', {'cut': cut}).status_code, 400)
