import os
import sys
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault('DJANGO_ENV', 'production')
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

from config.runtime import configure_native_threads
configure_native_threads()

from django.core.wsgi import get_wsgi_application


application = get_wsgi_application()

