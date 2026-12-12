"""Local production parity check: production settings, isolated DB and persistent data.

HTTP does not have access to the processing environment's data directory.
"""
from .production import *

QA_ROOT = BASE_DIR / 'artifacts' / 'territorial' / 'private'
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': QA_ROOT / 'qa.sqlite3', 'OPTIONS': {'timeout': 30}}}
TERRITORIAL_DATA_ROOT = QA_ROOT / 'cpanel-persistent-data'
ALLOWED_HOSTS = ['127.0.0.1', 'localhost', 'testserver']
CORS_ALLOWED_ORIGINS = ['http://127.0.0.1:4180', 'http://localhost:4180']
SECURE_SSL_REDIRECT = False  # Local HTTP only. Real production keeps HTTPS enabled.
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
TERRITORIAL_PROCESSING_ENABLED = False
# Accept passwords of isolated QA users created by the existing test harness.
PASSWORD_HASHERS = ['django.contrib.auth.hashers.PBKDF2PasswordHasher', 'django.contrib.auth.hashers.MD5PasswordHasher']
NODOTECH_EMAIL = ''
NODOTECH_PASSWORD = ''
