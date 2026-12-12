import os
from pathlib import Path

from django.conf import settings


def data_root():
    return Path(getattr(settings, 'TERRITORIAL_DATA_ROOT', os.getenv('TERRITORIAL_DATA_ROOT', str(settings.BASE_DIR / '.territorial'))))


def option(name, default=''):
    return getattr(settings, name, os.getenv(name, default))


# Public territorial envelope, never an individual owner's location.
DEFAULT_BBOX = [-71.3211, -32.5608, -71.2635, -32.5074]
MAX_BBOX = [-71.6, -32.8, -71.0, -32.3]
