"""Isolated QA using real existing parcel geometries, no owners or production writes.

python tools/territorial_qa.py setup
python tools/territorial_qa.py import_territorial_dem
python tools/territorial_qa.py runserver 127.0.0.1:8010 --noreload
"""
import json
import os
import secrets
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings.territorial_qa'
os.environ['DB_ENGINE'] = 'sqlite'
import django
django.setup()
from django.conf import settings
from django.core.management import call_command, execute_from_command_line

if __name__ == '__main__':
    if sys.argv[1:] == ['setup']:
        call_command('migrate', verbosity=0)
        from apps.accounts.models import User
        from apps.parcels.models import Parcel
        from apps.maps_app.models import ParcelMapGeometry
        password = secrets.token_urlsafe(30)
        for role in ['SUPERADMIN', 'OPERADOR', 'CONSULTA']:
            user, _ = User.objects.get_or_create(email=f'territorial-{role.lower()}@example.invalid',
                defaults={'role': role, 'actor_type': 'ADMIN_SISTEMA' if role == 'SUPERADMIN' else 'CENTRAL_MONITOREO'})
            user.set_password(password); user.save()
        # Existing SQLite is opened explicitly read-only. Only map geometry and parcel code are copied.
        source = sqlite3.connect((ROOT / 'db.sqlite3').as_uri() + '?mode=ro', uri=True)
        count = 0
        for code, coordinates, label in source.execute('SELECT p.codigo_parcela,g.coordinates,g.source_label '
                'FROM maps_app_parcelmapgeometry g JOIN parcels_parcel p ON g.parcela_id=p.id '
                'WHERE g.is_deleted=0 AND p.is_deleted=0'):
            parcel, _ = Parcel.objects.get_or_create(codigo_parcela=code)
            ParcelMapGeometry.objects.get_or_create(parcela=parcel, defaults={'coordinates': json.loads(coordinates), 'source_label': label})
            count += 1
        source.close()
        if count == 0 and (ROOT / 'data.json').is_file():
            # This checkout has no operational geometries, but an existing local export does.
            # Read only parcel codes and polygons; never import the fixture or personal records.
            exported = json.loads((ROOT / 'data.json').read_text(encoding='utf-8-sig'))
            codes = {r['pk']: r['fields']['codigo_parcela'] for r in exported if r['model'] == 'parcels.parcel'}
            for record in exported:
                if record['model'] != 'maps_app.parcelmapgeometry':
                    continue
                fields = record['fields']
                if not fields.get('coordinates') or fields['parcela'] not in codes:
                    continue
                parcel, _ = Parcel.objects.get_or_create(codigo_parcela=codes[fields['parcela']])
                ParcelMapGeometry.objects.get_or_create(parcela=parcel, defaults={
                    'coordinates': fields['coordinates'], 'source_label': 'Cartografía existente (exportación local)'})
                count += 1
        (settings.QA_ROOT / 'session.json').write_text(json.dumps({'password': password}), encoding='utf-8')
        print(f'QA aislado preparado: {count} geometrías reales, sin datos personales.')
    else:
        execute_from_command_line(['manage.py', *sys.argv[1:]])
