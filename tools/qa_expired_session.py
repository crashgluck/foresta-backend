"""Signed expired JWT fixture for the isolated QA database only. Never persist output."""
import json
import runpy
from datetime import timedelta
from pathlib import Path

runpy.run_path(str(Path(__file__).with_name('qa_environment.py')), run_name='qa_fixture')
from django.db import connection
from apps.accounts.models import User
from rest_framework_simplejwt.tokens import RefreshToken

assert Path(connection.settings_dict['NAME']).resolve().name == 'synthetic-qa.sqlite3'
user=User.objects.get(email='qa-superadmin@example.invalid')
refresh=RefreshToken.for_user(user)
access=refresh.access_token
access.set_exp(lifetime=timedelta(seconds=-60))
print(json.dumps({'access':str(access),'refresh':str(refresh)}))
