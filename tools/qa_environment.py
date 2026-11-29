"""Reproducible synthetic QA database; never opens the normal application database.

python tools/qa_environment.py seed --size 1500
python tools/qa_environment.py serve
"""
import argparse
import os
import sys
from datetime import timedelta, date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
QA_DIR = ROOT / 'artifacts' / 'qa-isolated'
QA_DB = QA_DIR / 'synthetic-qa.sqlite3'
sys.path.insert(0, str(ROOT))
os.environ['DJANGO_ENV'] = 'local'
os.environ['DB_ENGINE'] = 'sqlite'
os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
from django.conf import settings

QA_DIR.mkdir(parents=True, exist_ok=True)
settings.DATABASES['default']['NAME'] = QA_DB
settings.MEDIA_ROOT = QA_DIR / 'media'
settings.SERVE_MEDIA_FILES = True
settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
settings.CORS_ALLOWED_ORIGINS = ['http://127.0.0.1:3001', 'http://localhost:3001', 'http://127.0.0.1:4175', 'http://127.0.0.1:4176']
settings.NODOTECH_EMAIL = ''
settings.NODOTECH_PASSWORD = ''
import django
django.setup()
from django.core.management import call_command
from django.db import connection, transaction
from django.utils import timezone

def seed(size):
    assert Path(connection.settings_dict['NAME']).resolve() == QA_DB.resolve()
    call_command('migrate', verbosity=0)
    from apps.accounts.models import User
    from apps.parcels.models import Parcel
    from apps.people.models import Person, ParcelOwnership, ParcelResident
    from apps.vehicles.models import Vehicle
    from apps.notes.models import AdministrativeNote
    from apps.access_control.models import AccessRecord
    from apps.operations.models import OperationArea, OperationTaskType, OperationTask
    from apps.geo_operations.models import GeoAssetCategory, GeoAsset
    from apps.works.models import ParcelWorkStatus
    from apps.utilities.models import ServiceHistory
    from apps.finance.models import FinancialMovement
    with transaction.atomic():
        users = []
        for role in ['SUPERADMIN', 'ADMINISTRADOR', 'OPERADOR', 'CONSULTA']:
            user, _ = User.objects.get_or_create(email=f'qa-{role.lower()}@example.invalid', defaults={'role': role, 'actor_type': 'ADMIN_SISTEMA' if role != 'CONSULTA' else 'CONSULTA_EJECUTIVA', 'first_name': 'QA', 'last_name': role})
            if not user.password or not user.has_usable_password():
                user.set_password('QA-local-only-2026!')
                user.save()
            users.append(user)
        area, _ = OperationArea.objects.get_or_create(slug='qa-territorio', defaults={'name':'QA Territorio'})
        kind, _ = OperationTaskType.objects.get_or_create(slug='qa-mantencion', defaults={'name':'QA Mantención'})
        category, _ = GeoAssetCategory.objects.get_or_create(slug='qa-puntos', defaults={'name':'QA Puntos de prueba', 'geometry_type':'POINT'})
        now = timezone.now()
        for i in range(1, size + 1):
            parcel, _ = Parcel.objects.get_or_create(codigo_parcela=f'QA-{i}', defaults={'estado':['ACTIVA','INACTIVA','SUSPENDIDA'][i%3], 'observaciones_generales':'QA: texto extenso de prueba. ' * (15 if i%10 == 0 else 1)})
            person, _ = Person.objects.get_or_create(email=f'qa-person-{i}@example.invalid', defaults={'nombre_completo':f'QA Persona {i:04d} ' + ('Nombre y apellidos especialmente extensos para revisar legibilidad y alineación' if i%5 == 0 else 'Prueba'), 'notas':'QA sintético', 'activo':i%7 != 0})
            ParcelOwnership.objects.get_or_create(parcela=parcel, persona=person, tipo='PRINCIPAL', defaults={'fecha_inicio':date(2018+i%8,1,1)})
            if i%3 == 0:
                ParcelResident.objects.get_or_create(parcela=parcel, persona=person, defaults={'observaciones':'QA residente ficticio'})
            Vehicle.objects.get_or_create(parcela=parcel, ppu=f'QA{i:06d}', defaults={'persona':person, 'marca':'QA', 'modelo':'Modelo de prueba', 'observaciones':'QA vehículo ficticio'})
            AdministrativeNote.objects.get_or_create(parcela=parcel, texto='QA: seguimiento administrativo. '* (25 if i%10 == 0 else 1), defaults={'fecha_evento':date(2020+i%6,1,1)})
            AccessRecord.objects.get_or_create(parcela=parcel, full_name=f'QA Visitante {i}', defaults={'access_datetime':now-timedelta(days=i%365), 'motive':'QA visita ficticia', 'persona':person})
            ServiceHistory.objects.get_or_create(parcela=parcel, numero_orden=f'QA-{i}', defaults={'descripcion':'QA mantención histórica ficticia', 'fecha_ingreso':date(2020+i%6,1,1)})
            if i <= min(size, 120):
                status=['DETECTED','EVALUATED','ASSIGNED','IN_PROGRESS','EXECUTED','VERIFICATION','CLOSED'][i%7]
                point={'type':'Point','coordinates':[-71.26869+(i%10)*.00015,-32.53337+(i//10)*.00015]}
                asset, _ = GeoAsset.objects.update_or_create(code=f'QA-{i}', defaults={'title':f'QA Instalación {i}', 'category':category, 'geometry_type':'POINT','geometry':point})
                asset.save()
                task, _ = OperationTask.objects.update_or_create(code=f'QA-TASK-{i:04d}', defaults={'title':f'QA Tarea {i:04d} ' + ('Descripción de trabajo extensa para revisar tarjetas en todas las columnas' if i%4 == 0 else 'Mantención'), 'area':area,'task_type':kind,'parcela':parcel,'geo_asset':asset,'geometry':point,'status':status,'executor_user':users[0],'registered_by':users[0],'priority':['LOW','MEDIUM','HIGH','CRITICAL'][i%4], 'due_at':now+timedelta(days=i%20-10),'verification_at':now if status=='CLOSED' else None,'obtained_result':'QA resultado ficticio' if status in ['EXECUTED','VERIFICATION','CLOSED'] else ''})
                task.save()
                ParcelWorkStatus.objects.get_or_create(parcela=parcel)
    if not FinancialMovement.objects.exists():
        call_command('seed_dashboard_finance', days=90, seed=42, verbosity=0)
    FinancialMovement.objects.all().update(description='QA: movimiento ficticio generado exclusivamente para pruebas')
    connection.check_constraints()
    print({'database':str(QA_DB),'parcels':Parcel.objects.count(),'people':Person.objects.count(),'tasks':OperationTask.objects.count(),'assets':GeoAsset.objects.count()})

if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action', choices=['seed','serve'])
    parser.add_argument('--size', type=int, choices=[30,300,1500], default=300)
    args=parser.parse_args()
    if args.action=='seed': seed(args.size)
    else: call_command('runserver','127.0.0.1:8001',use_reloader=False)
