"""Read-only provider verification and real DEM analyses in isolated QA storage."""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings.territorial_qa'
os.environ['DB_ENGINE'] = 'sqlite'
import django
django.setup()
from django.conf import settings
from django.core.management import call_command
from django.utils import timezone
from apps.accounts.models import User
from apps.territorial.models import AnalysisJob, Dataset
from apps.territorial.providers import weather, satellite_search

report = {'checked_at': timezone.now().isoformat(), 'checks': []}
target = sys.argv[1] if len(sys.argv) > 1 else 'providers'
output = ROOT / 'artifacts' / 'territorial' / f'live-{target}-results.json'
output.parent.mkdir(parents=True, exist_ok=True)
def check(name, fn):
    try:
        result = fn()
        report['checks'].append({'name': name, 'pass': True, 'result': result})
        print('PASS', name, json.dumps(result)[:700], flush=True)
    except Exception as exc:
        report['checks'].append({'name': name, 'pass': False, 'error': str(exc)[:500]})
        print('FAIL', name, type(exc).__name__, flush=True)
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')


def weather_check():
    result = weather(-32.534, -71.292)
    data = result['data']
    assert len(data['hourly']['time']) >= 168
    assert len(data['hourly']['time']) == len(data['hourly']['temperature_2m'])
    return {'hours': len(data['hourly']['time']), 'start': data['hourly']['time'][0], 'end': data['hourly']['time'][-1],
        'timezone': data['timezone'], 'model_elevation_m': data.get('elevation'), 'stale': result['stale'],
        'units': data['hourly_units'], 'fetched_at': result['fetched_at']}


def satellite_check(source):
    result = satellite_search('2025-01-01', '2025-01-30', 40, source=source)
    scenes = result['data']['scenes']
    assert scenes
    return {'source': source, 'scenes': len(scenes), 'first': scenes[0]['id'], 'acquired_at': scenes[0]['datetime'],
        'cloud_cover': scenes[0]['cloud_cover'], 'asset_keys': list(scenes[0]['assets']), 'stale': result['stale']}


def analysis_check(kind, parameters):
    dataset = Dataset.objects.filter(kind='DEM', active=True).first()
    assert dataset, 'Falta DEM real importado.'
    user = User.objects.get(email='territorial-superadmin@example.invalid')
    job = AnalysisJob.objects.create(kind=kind, dataset=dataset, parameters=parameters, created_by=user)
    call_command('process_territorial_jobs', job=str(job.pk))
    job.refresh_from_db()
    assert job.status == 'COMPLETED', job.error
    return {'job_id': str(job.pk), 'dataset_id': str(dataset.pk), 'source': dataset.source,
        'dataset_checksum': dataset.checksum, 'status': job.status, 'result': job.result}


if __name__ == '__main__':
    target = sys.argv[1] if len(sys.argv) > 1 else 'providers'
    if target == 'providers':
        check('Open-Meteo live forecast', weather_check)
        check('CDSE live Sentinel-2 catalog', lambda: satellite_check('cdse'))
        check('Earth Search live COG catalog', lambda: satellite_check('earthsearch'))
    elif target == 'analysis':
        check('Real Copernicus hydrology', lambda: analysis_check('HYDROLOGY', {'rainfall_mm': 50, 'runoff_coefficient': .35,
            'stream_threshold_ha': 25, 'resolution_m': 30}))
        check('Real Copernicus viewshed', lambda: analysis_check('VIEWSHED', {'observers': [{'position': [-71.292, -32.534],
            'height_m': 10, 'heading_deg': 0, 'fov_deg': 360}], 'radius_m': 1500, 'target_height_m': 0, 'resolution_m': 60}))
    elif target == 'satellite':
        user = User.objects.get(email='territorial-superadmin@example.invalid')
        def run():
            row = AnalysisJob.objects.create(kind='SATELLITE', created_by=user,
                parameters={'start': '2025-01-01', 'end': '2025-01-30', 'clouds': 40})
            call_command('process_territorial_jobs', job=str(row.pk))
            row.refresh_from_db()
            assert row.status == 'COMPLETED', row.error
            return {'job_id': str(row.pk), **row.result}
        check('Real Sentinel-2 composites and indices', run)
    if any(not row['pass'] for row in report['checks']):
        sys.exit(1)
