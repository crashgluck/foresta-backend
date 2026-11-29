from rest_framework.test import APITestCase
from apps.accounts.models import User
from apps.people.models import Person

class CompactOptionsTests(APITestCase):
    def test_minimal_scoped_options_and_permissions(self):
        person=Person.objects.create(nombre_completo='QA Persona',email='qa-person@example.invalid')
        user=User.objects.create_user(email='qa@example.invalid',password='QA-test',role='CONSULTA')
        self.assertEqual(self.client.get('/api/v1/personas/options/').status_code,401)
        self.client.force_authenticate(user)
        response=self.client.get('/api/v1/personas/options/')
        self.assertEqual(response.status_code,200)
        self.assertEqual(set(response.data[0]),{'id','nombre_completo','email'})
        person.is_deleted=True;person.save()
        self.assertEqual(self.client.get('/api/v1/personas/options/').data,[])
        user.actor_type='PORTAL_ACCESO';user.save()
        self.assertEqual(self.client.get('/api/v1/personas/options/').status_code,403)
