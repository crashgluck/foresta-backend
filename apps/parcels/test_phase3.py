from rest_framework.test import APITestCase
from apps.accounts.models import User
from apps.parcels.models import Parcel

class ParcelValidationTests(APITestCase):
    def setUp(self):
        self.user=User.objects.create_user(email='qa@example.invalid',password='QA-test',role='OPERADOR')
        self.client.force_authenticate(self.user)

    def test_invalid_create_is_structured_400(self):
        response=self.client.post('/api/v1/parcelas/',{'codigo_parcela':'INVALIDO','estado':'ACTIVA'})
        self.assertEqual(response.status_code,400)
        self.assertIn('codigo_parcela',response.data['errors'])
        self.assertEqual(Parcel.objects.count(),0)

    def test_normalization_and_collision_preserve_original(self):
        Parcel.objects.create(codigo_parcela='N-19')
        response=self.client.post('/api/v1/parcelas/',{'codigo_parcela':' n - 0019 ','estado':'ACTIVA'})
        self.assertEqual(response.status_code,400,response.data)
        self.assertEqual(Parcel.objects.count(),1)

    def test_invalid_patch_keeps_existing_value(self):
        parcel=Parcel.objects.create(codigo_parcela='QA-1')
        response=self.client.patch(f'/api/v1/parcelas/{parcel.pk}/',{'codigo_parcela':'BAD'},format='json')
        self.assertEqual(response.status_code,400)
        parcel.refresh_from_db()
        self.assertEqual(parcel.codigo_parcela,'QA-1')
