from .base import *  # noqa

DEBUG = True

# Evaluación local del proveedor público. Producción conserva su configuración explícita.
OPEN_METEO_MODE = os.getenv('OPEN_METEO_MODE', 'noncommercial')

# En desarrollo local trabajamos siempre con SQLite para evitar tocar MySQL/cPanel por accidente.
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
        'CONN_MAX_AGE': 0,
        'OPTIONS': {
            'timeout': SQLITE_TIMEOUT_SECONDS,
        },
    }
}
