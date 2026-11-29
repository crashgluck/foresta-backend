import os, sys
from pathlib import Path
root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
os.chdir(root)
os.environ['DJANGO_ENV'] = 'local'
os.environ['DB_ENGINE'] = 'sqlite'
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django
django.setup()
from apps.data_imports.services import excel_importer
# The importer accesses cells by coordinate: normal mode avoids reparsing XML per cell.
original = excel_importer.load_workbook
def cached_workbook(*args, **kwargs):
    kwargs['read_only'] = False
    return original(*args, **kwargs)
excel_importer.load_workbook = cached_workbook
from django.core.management import execute_from_command_line
execute_from_command_line(['manage.py', *sys.argv[1:]])
