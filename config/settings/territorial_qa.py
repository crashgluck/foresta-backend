"""Local validation only. Never reads/writes the application's database."""
from .test import *  # noqa: F403

QA_ROOT = BASE_DIR / 'artifacts' / 'territorial' / 'private'
QA_ROOT.mkdir(parents=True, exist_ok=True)
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': QA_ROOT / 'qa.sqlite3', 'OPTIONS': {'timeout': 30}}}
MEDIA_ROOT = QA_ROOT / 'media'
TERRITORIAL_DATA_ROOT = QA_ROOT / 'data'
OPEN_METEO_MODE = 'noncommercial'  # Local evaluation, not a production-use authorization.
CORS_ALLOWED_ORIGINS = ['http://127.0.0.1:4180', 'http://localhost:4180']
ALLOWED_HOSTS = ['127.0.0.1', 'localhost', 'testserver']
API_LIST_CACHE_SECONDS = 0
API_DETAIL_CACHE_SECONDS = 0
NODOTECH_EMAIL = ''
NODOTECH_PASSWORD = ''
