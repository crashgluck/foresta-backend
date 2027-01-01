from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APITestCase

from apps.accounts.models import User
from apps.parcels.models import Parcel
from apps.people.models import Person, ParcelOwnership
from apps.operations.models import OperationArea, OperationTaskType, OperationTaskHistory


class ForestFlowTests(APITestCase):
    root = '/api/v1/territorial/interactive/'
    tasks = '/api/v1/operations/tasks/'

    def setUp(self):
        self.user = User.objects.create_user(email='flow@example.invalid', role='CONSULTA')
        self.parcel = Parcel.objects.create(pk=514, codigo_parcela='T-20')
        self.url = self.root + 'parcels/514/?code=T-20'
        today = timezone.localdate()
        for name, dates in [('Principal', dict(tipo='PRINCIPAL')), ('Compartido', dict(fecha_fin=today)),
                            ('Antiguo', dict(fecha_fin=today - timedelta(days=1))),
                            ('Futuro', dict(fecha_inicio=today + timedelta(days=1)))]:
            person = Person.objects.create(nombre_completo=name, email='private@example.invalid')
            ParcelOwnership.objects.create(parcela=self.parcel, persona=person, **dates)

    def test_blocked_and_anonymous(self):
        for url in [self.url, self.root+'search/?mode=owner&q=Principal', self.root+'buildings/test/']:
            self.client.force_authenticate(None)
            self.assertEqual(self.client.get(url).status_code, 401)
            for actor in ['PORTAL_ACCESO', 'OPERADOR_DRONE']:
                self.user.role = 'ADMINISTRADOR'
                self.user.actor_type = actor
                self.client.force_authenticate(self.user)
                self.assertEqual(self.client.get(url).status_code, 403)
            self.user.actor_type = 'ADMIN_SISTEMA'
            self.user.is_active = False
            self.assertEqual(self.client.get(url).status_code, 403)
            self.user.is_active = True

    def test_identity_and_current_ownership(self):
        self.client.force_authenticate(self.user)
        stale = self.client.get(self.root+'parcels/514/?code=S-30')
        self.assertEqual(stale.status_code, 409)
        self.assertNotIn('ownerships', stale.data)
        result = self.client.get(self.url)
        self.assertIn('no-store', result['Cache-Control'])
        self.assertNotIn(b'private@example.invalid', result.content)
        self.assertEqual(result.data['geometry_status'], 'pending_refresh')
        self.assertIsNone(result.data['geometry_area_m2']['value'])
        states = {o['person']['name']: o['state'] for o in result.data['ownerships']}
        self.assertEqual(states, dict(Principal='current', Compartido='current', Antiguo='historical', Futuro='future'))
        for name, state in states.items():
            matches = self.client.get(self.root+'search/', {'mode':'owner','q':name}).data['results']
            self.assertEqual([m['id'] for m in matches], [514] if state == 'current' else [])
        self.assertEqual(self.client.get(self.root+'resources/associations.json/').status_code, 404)

    def test_save_validation_history_and_parcel_filter(self):
        payload = dict(title='Prueba controlada', parcela=514, origin='MAP', priority='HIGH',
                       area=OperationArea.objects.create(name='QA',slug='forest-qa').pk,
                       task_type=OperationTaskType.objects.create(name='QA',slug='forest-qa').pk)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.post(self.tasks, payload, format='json').status_code, 403)
        self.user.role = 'OPERADOR'
        self.assertEqual(self.client.post(self.tasks, dict(payload,status='CLOSED'), format='json').status_code, 400)
        result = self.client.post(self.tasks, payload, format='json')
        self.assertEqual(result.status_code, 201, result.data)
        pk = result.data['id']
        self.assertTrue(OperationTaskHistory.objects.filter(task_id=pk, action='created').exists())
        self.assertEqual(self.client.patch(f'{self.tasks}{pk}/', {'status':'CLOSED'}, format='json').status_code, 400)
        rows = self.client.get(self.tasks, {'parcela':514,'status':'DETECTED'}).json()['results']
        self.assertEqual([(r['id'],r['parcela_code']) for r in rows], [(pk,'T-20')])
        self.assertFalse(self.client.get(self.tasks, {'parcela':159}).json()['results'])
