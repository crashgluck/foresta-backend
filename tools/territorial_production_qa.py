"""Local-only production profile; actively forbids GIS imports in the HTTP process."""
import importlib.abc
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['DB_ENGINE'] = 'sqlite'
os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings.territorial_production_qa'


class NoGIS(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'rasterio', 'numpy', 'pyproj', 'shapely'}:
            raise ImportError('GIS deliberately unavailable in production-parity HTTP test')
        return None


sys.meta_path.insert(0, NoGIS())
from django.core.management import execute_from_command_line
execute_from_command_line(['manage.py', *sys.argv[1:]])
