"""Isolated BRIFO browser QA; exclusively synthetic data and local services."""
import os
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ['DJANGO_ENV']='local'
os.environ['DJANGO_SETTINGS_MODULE']='config.settings'
from django.conf import settings
QA=ROOT/'artifacts'/'brifo'
QA.mkdir(parents=True,exist_ok=True)
settings.DATABASES['default']['NAME']=QA/'qa.sqlite3'
settings.MEDIA_ROOT=QA/'media'
settings.CORS_ALLOWED_ORIGINS=['http://127.0.0.1:4178','http://localhost:4178']
settings.API_LIST_CACHE_SECONDS=0
settings.API_DETAIL_CACHE_SECONDS=0
settings.MAPS_OWNERS_CACHE_SECONDS=0
settings.NODOTECH_EMAIL=''
settings.NODOTECH_PASSWORD=''
import django
django.setup()
from django.core.management import call_command

if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='serve':
        call_command('runserver','127.0.0.1:8002',use_reloader=False)
    else:
        call_command('migrate',verbosity=0)
        from apps.accounts.models import User
        from apps.parcels.models import Parcel
        from apps.maps_app.models import ParcelMapGeometry
        for role in ['SUPERADMIN','OPERADOR','CONSULTA']:
            user,_=User.objects.get_or_create(email=f'brifo-{role.lower()}@example.invalid',defaults={'role':role,'actor_type':'ADMIN_SISTEMA' if role=='SUPERADMIN' else 'CENTRAL_MONITOREO'})
            user.set_password('Brifo-QA-Only-2026!');user.save()
        for i in range(1,5):
            parcel,_=Parcel.objects.get_or_create(codigo_parcela=f'QA-{i}')
            lng=-71.272+i*.001;lat=-32.535
            ParcelMapGeometry.objects.get_or_create(parcela=parcel,defaults={'coordinates':[[lat,lng],[lat,lng+.0006],[lat+.0007,lng+.0006],[lat+.0007,lng],[lat,lng]]})
        call_command('seed_brifo')
        print('QA aislado BRIFO listo en artifacts/brifo/qa.sqlite3')
