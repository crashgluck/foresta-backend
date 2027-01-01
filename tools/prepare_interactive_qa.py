"""Prepare a local QA identity in the isolated QA DB; never use application settings."""
import json
import os
from pathlib import Path
import sys
import sqlite3

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings.forest_qa'

import django
django.setup()

from django.conf import settings
from django.core.management import call_command
from apps.accounts.models import User
from rest_framework_simplejwt.tokens import RefreshToken


def main():
    expected = (BACKEND / 'artifacts/territorial/private/forest.sqlite3').resolve()
    if Path(settings.DATABASES['default']['NAME']).resolve() != expected:
        raise RuntimeError('QA solamente: base de datos inesperada.')
    call_command('migrate', verbosity=0)
    from apps.parcels.models import Parcel
    from apps.maps_app.models import ParcelMapGeometry
    from django.db import transaction
    # Preserve the real PKs. The generic territorial QA import renumbers parcels.
    source = (BACKEND / 'db.sqlite3').as_uri() + '?mode=ro'
    with sqlite3.connect(source, uri=True) as db, transaction.atomic():
        rows = db.execute('SELECT p.id,p.codigo_parcela,g.coordinates FROM parcels_parcel p '
                          'JOIN maps_app_parcelmapgeometry g ON g.parcela_id=p.id '
                          'WHERE p.is_deleted=0 AND g.is_deleted=0')
        for pk, code, raw in rows:
            parcel, _ = Parcel.objects.get_or_create(pk=pk, codigo_parcela=code)
            ParcelMapGeometry.objects.update_or_create(parcela=parcel, defaults={'coordinates': json.loads(raw)})
    user, _ = User.objects.get_or_create(email='interactive-forest-qa@example.invalid', defaults={
        'role': 'SUPERADMIN', 'actor_type': 'ADMIN_SISTEMA', 'is_active': True,
    })
    refresh = RefreshToken.for_user(user)
    file = expected.parent / 'interactive-session.json'
    file.write_text(json.dumps({'access': str(refresh.access_token), 'refresh': str(refresh)}), encoding='utf8')
    print('Sesión QA escrita en artifacts/territorial/private/interactive-session.json (no publicar).')


if __name__ == '__main__':
    main()
