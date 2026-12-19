"""Low-resource defaults, configured before imports can initialize native thread pools."""
import os
import sys

THREAD_VARIABLES = ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS',
    'NUMEXPR_NUM_THREADS', 'GDAL_NUM_THREADS', 'OPJ_NUM_THREADS')


def require_python_310():
    if sys.version_info[:2] != (3, 10):
        version = '.'.join(str(part) for part in sys.version_info[:3])
        raise RuntimeError(f'Foresta requiere Python 3.10.x. Intérprete actual: {version}. Activa el entorno virtual de Python 3.10.')


def configure_native_threads():
    for name in THREAD_VARIABLES:
        os.environ.setdefault(name, '1')
