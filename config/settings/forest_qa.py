from .territorial_qa import *  # noqa

DATABASES['default']['NAME'] = QA_ROOT / 'forest.sqlite3'
CORS_ALLOWED_ORIGINS = ['http://127.0.0.1:4187']
