"""Fixed provider endpoints, bounded responses, persistent cache, retries and stale provenance."""
import hashlib
import json
import logging
import math
import time
from datetime import timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.core.cache import cache
from django.utils import timezone
from rest_framework.exceptions import APIException

from .conf import DEFAULT_BBOX, option
from .models import ProviderSnapshot
from .worker_db import refresh_worker_connections

logger = logging.getLogger(__name__)


class ProviderUnavailable(APIException):
    status_code = 503
    default_detail = 'Proveedor no disponible. Intenta nuevamente.'


def request_json(url, *, data=None, headers=None):
    request = Request(url, data=json.dumps(data).encode() if data is not None else None,
        headers={'User-Agent': 'Foresta-Territorial/1.0', **({'Content-Type': 'application/json'} if data is not None else {}), **(headers or {})})
    for attempt in range(2):
        try:
            with urlopen(request, timeout=15) as response:
                raw = response.read(5_000_001)
                if len(raw) > 5_000_000:
                    raise ValueError('Respuesta excede el límite permitido.')
                return json.loads(raw)
        except (URLError, TimeoutError, OSError, ValueError) as exc:
            # Do not log URL/query, tokens or upstream response bodies.
            retry = not isinstance(exc, HTTPError) or exc.code in [429, 500, 502, 503, 504]
            if attempt or not retry:
                logger.warning('Territorial provider request failed: %s', type(exc).__name__)
                raise ProviderUnavailable() from None
            time.sleep(0.25)


def cached(provider, parameters, fetch, seconds):
    key = hashlib.sha256(json.dumps([provider, parameters], sort_keys=True).encode()).hexdigest()
    now = timezone.now()
    refresh_worker_connections()
    snapshot = ProviderSnapshot.objects.filter(key=key).first()

    def result(row, stale=False):
        return {'data': row.payload, 'provider': provider, 'fetched_at': row.fetched_at.isoformat(),
            'expires_at': row.expires_at.isoformat(), 'stale': stale,
            'warning': 'Datos guardados: proveedor temporalmente no disponible.' if stale else None}

    if snapshot and snapshot.expires_at > now:
        return result(snapshot)
    lock = 'territorial-provider-' + key
    if not cache.add(lock, True, timeout=40):
        if snapshot:
            return result(snapshot, True)
        raise ProviderUnavailable('Consulta en curso; vuelve a intentar en unos segundos.')
    try:
        payload = fetch()
        refresh_worker_connections()
        snapshot, _ = ProviderSnapshot.objects.update_or_create(key=key, defaults={
            'provider': provider, 'payload': payload, 'expires_at': now + timedelta(seconds=seconds)})
        return result(snapshot)
    except ProviderUnavailable:
        if snapshot and now - snapshot.fetched_at < timedelta(days=7):
            return result(snapshot, True)
        raise
    finally:
        refresh_worker_connections()
        cache.delete(lock)


HOURLY = ['temperature_2m', 'relative_humidity_2m', 'precipitation', 'wind_speed_10m',
    'wind_direction_10m', 'wind_gusts_10m', 'et0_fao_evapotranspiration']


FORECAST_HOURLY = list(dict.fromkeys(HOURLY + ['precipitation_probability', 'rain',
    'wind_speed_80m', 'wind_speed_180m', 'wind_direction_80m', 'wind_direction_180m',
    'temperature_80m', 'temperature_180m']))


def weather(latitude, longitude, start=None, end=None):
    mode = option('OPEN_METEO_MODE', 'disabled')
    if mode not in ['noncommercial', 'customer', 'selfhosted']:
        raise ProviderUnavailable('Configura OPEN_METEO_MODE según la licencia de uso antes de consultar meteorología.')
    history = bool(start)
    variables = HOURLY if history else FORECAST_HOURLY
    params = {'latitude': round(latitude, 4), 'longitude': round(longitude, 4),
        'hourly': ','.join(variables), 'timezone': 'America/Santiago', 'wind_speed_unit': 'kmh'}
    history = bool(start)
    if history:
        params.update(start_date=str(start), end_date=str(end))
    else:
        params.update(forecast_days=7, past_days=7, models='best_match', current=','.join(HOURLY[:-1]))
    if mode == 'customer':
        key = option('OPEN_METEO_API_KEY')
        if not key:
            raise ProviderUnavailable('Falta OPEN_METEO_API_KEY; no se ha contratado ningún plan.')
        base = 'https://customer-archive-api.open-meteo.com/v1/archive' if history else 'https://customer-api.open-meteo.com/v1/forecast'
    elif mode == 'selfhosted':
        base = option('OPEN_METEO_SELFHOSTED_URL').rstrip('/') + ('/v1/archive' if history else '/v1/forecast')
        if not base.startswith(('https://', 'http://127.0.0.1', 'http://localhost')):
            raise ProviderUnavailable('Configura un servidor Open-Meteo propio válido.')
    else:
        base = 'https://archive-api.open-meteo.com/v1/archive' if history else 'https://api.open-meteo.com/v1/forecast'

    def fetch():
        wire = dict(params)
        if mode == 'customer':
            wire['apikey'] = key
        payload = request_json(base + '?' + urlencode(wire))
        if not isinstance(payload.get('hourly', {}).get('time'), list):
            raise ProviderUnavailable('El proveedor devolvió una serie meteorológica inválida.')
        for variable in variables:
            values = payload['hourly'].get(variable)
            if not isinstance(values, list) or len(values) != len(payload['hourly']['time']):
                raise ProviderUnavailable('Serie meteorológica incompleta: ' + variable)
        payload['requested_location'] = {'latitude': params['latitude'], 'longitude': params['longitude']}
        payload['attribution'] = 'Weather data by Open-Meteo.com (CC BY 4.0)'
        payload['wind_convention'] = 'Dirección meteorológica de procedencia, grados horarios desde el norte.'
        payload['data_kind'] = 'historical_reanalysis' if history else 'forecast_and_recent_model'
        return payload

    return cached('open-meteo', [mode, params], fetch, 86400 if history else 3600)


def satellite_search(start, end, clouds, bbox=None, source='cdse'):
    bbox = bbox or DEFAULT_BBOX
    parameters = {'collections': ['sentinel-2-l2a'], 'bbox': bbox,
        'datetime': f'{start}T00:00:00Z/{end}T23:59:59Z', 'limit': 30}
    base = 'https://stac.dataspace.copernicus.eu/v1/search' if source == 'cdse' else 'https://earth-search.aws.element84.com/v1/search'

    def fetch():
        # GET is supported by both STAC servers; filter locally as EO property schemas differ.
        query = {**parameters, 'collections': 'sentinel-2-l2a', 'bbox': ','.join(map(str, bbox))}
        raw = request_json(base + '?' + urlencode(query))
        features = raw.get('features')
        if not isinstance(features, list):
            raise ProviderUnavailable('Catálogo STAC inválido.')
        scenes = []
        known_clouds = []
        for f in features:
            p = f.get('properties', {})
            cloud = p.get('eo:cloud_cover')
            if not isinstance(cloud, (int, float)) or not math.isfinite(cloud) or not 0 <= cloud <= 100:
                continue
            known_clouds.append(cloud)
            if cloud > clouds:
                continue
            scenes.append({'id': f['id'], 'datetime': p.get('datetime') or p.get('start_datetime'),
                'cloud_cover': cloud, 'bbox': f.get('bbox'), 'collection': f.get('collection'),
                'assets': f.get('assets', {}), 'properties': p})
        scenes.sort(key=lambda f: f['datetime'] or '', reverse=True)
        return {'scenes': scenes, 'source': base, 'cloud_limit': clouds,
            'candidate_count': len(features), 'minimum_cloud_cover': min(known_clouds) if known_clouds else None,
            'unknown_cloud_count': len(features) - len(known_clouds),
            'searched_start': str(start), 'searched_end': str(end),
            'empty_reason': None if scenes else 'date_range' if not features else 'cloud_filter' if known_clouds else 'cloud_metadata',
            'truncated': bool(raw.get('links') and any(x.get('rel') == 'next' for x in raw['links'])),
            'limitations': 'Nubosidad de escena completa; no certifica cielo despejado en Foresta. Máximo 30 candidatos por consulta.'}
    return cached('sentinel-stac-' + source, [2, parameters, clouds], fetch, 21600)
