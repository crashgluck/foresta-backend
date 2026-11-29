from io import BytesIO
from tempfile import TemporaryDirectory
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image
from rest_framework.test import APITestCase
from apps.accounts.models import User
from apps.operations.models import OperationTask, OperationArea, OperationTaskType


class OperationalSecurityTests(APITestCase):
    def setUp(self):
        self.media = TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        self.override = override_settings(MEDIA_ROOT=self.media.name)
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.area = OperationArea.objects.create(name='QA', slug='qa')
        self.kind = OperationTaskType.objects.create(name='QA', slug='qa')
        self.task = OperationTask.objects.create(title='QA', area=self.area, task_type=self.kind)
        self.url = f'/api/v1/operations/tasks/{self.task.pk}/evidences/'

    def authenticate(self, role):
        user = User.objects.create_user(email=f'{role}@example.invalid', password='QA-test', role=role)
        self.client.force_authenticate(user)

    def test_read_only_cannot_mutate_comments_or_evidence(self):
        self.authenticate('CONSULTA')
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(self.client.post(self.url, {'evidence_type':'DOCUMENT', 'file':SimpleUploadedFile('qa.txt',b'QA')}).status_code, 403)
        self.assertEqual(self.client.post(f'/api/v1/operations/tasks/{self.task.pk}/comments/', {'comment':'QA'}).status_code, 403)

    def test_operator_uploads_synthetic_photo_and_metadata(self):
        self.authenticate('OPERADOR')
        data = BytesIO()
        Image.new('RGB',(8,8),'blue').save(data,format='PNG')
        response = self.client.post(self.url, {'evidence_type':'PHOTO', 'file':SimpleUploadedFile('qa.png',data.getvalue(),content_type='image/png')})
        self.assertEqual(response.status_code,201,response.data)
        self.assertEqual(response.data['original_name'],'qa.png')
        self.assertTrue(response.data['file_url'])

    def test_photo_content_and_extension_validated(self):
        self.authenticate('OPERADOR')
        for name in ['qa.exe','qa.jpg']:
            response=self.client.post(self.url,{'evidence_type':'PHOTO','file':SimpleUploadedFile(name,b'<html>QA</html>')})
            self.assertEqual(response.status_code,400,response.data)

    def test_missing_task_is_not_accessible(self):
        self.authenticate('CONSULTA')
        self.assertEqual(self.client.get('/api/v1/operations/tasks/999999/evidences/').status_code,404)
