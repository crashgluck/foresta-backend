"""Real Sentinel-2 L2A COG processing, bounded to Foresta, with explicit radiometry/SCL."""
import math
from datetime import datetime
from urllib.parse import urlparse

from .conf import DEFAULT_BBOX
from .models import Dataset
from .processing import artifact_path, save_json

ALLOWED_COG_HOSTS = {'sentinel-cogs.s3.us-west-2.amazonaws.com', 'sentinel-cogs.s3.amazonaws.com',
    'e84-earth-search-sentinel-data.s3.us-west-2.amazonaws.com', 'e84-earth-search-sentinel-data.s3.amazonaws.com'}


def read_band(asset, bbox, transform, width, height, *, categorical=False):
    import numpy as np
    import rasterio
    from rasterio.warp import reproject, Resampling, transform_bounds
    from rasterio.windows import from_bounds

    url = asset.get('href', '')
    parsed = urlparse(url)
    if parsed.scheme != 'https' or parsed.hostname not in ALLOWED_COG_HOSTS or parsed.username or parsed.password:
        raise ValueError('COG fuera de los proveedores públicos autorizados.')
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_HTTP_CONNECTTIMEOUT=10,
            GDAL_HTTP_TIMEOUT=30, GDAL_HTTP_MAX_RETRY=1, GDAL_PAM_ENABLED='NO'), rasterio.open(url, driver='GTiff') as src:
        extent = transform_bounds('EPSG:4326', src.crs, *bbox, densify_pts=21)
        window = from_bounds(*extent, src.transform).round_offsets().round_lengths()
        data = src.read(1, window=window, masked=True).astype('float32').filled(np.nan)
        target = np.full((height, width), np.nan, dtype='float32')
        reproject(data, target, src_transform=src.window_transform(window), src_crs=src.crs,
            src_nodata=np.nan, dst_transform=transform, dst_crs='EPSG:4326', dst_nodata=np.nan,
            resampling=Resampling.nearest if categorical else Resampling.bilinear)
    if categorical:
        return target
    bands = asset.get('raster:bands', [])
    if not bands or 'scale' not in bands[0]:
        raise ValueError('El catálogo no declara escala radiométrica; no se asumen reflectancias.')
    band = bands[0]
    return target * band['scale'] + band.get('offset', 0)


def run_satellite(job):
    import hashlib
    import numpy as np
    from PIL import Image
    from rasterio.transform import from_bounds
    from .hydrology import normalized_difference
    from .providers import satellite_search

    p = job.parameters
    from .extent import territory_bbox
    bbox = p.get('bbox') or territory_bbox()
    result = satellite_search(p['start'], p['end'], p.get('clouds', 25), bbox=bbox, source='earthsearch')
    scenes = result['data']['scenes']
    if not scenes:
        raise ValueError('No hay escenas COG para esa fecha y filtro de nubosidad.')
    scene = min(scenes, key=lambda s: s['cloud_cover'])
    required = ['red', 'green', 'blue', 'nir', 'swir16', 'swir22', 'scl']
    if any(key not in scene['assets'] for key in required):
        raise ValueError('La escena no contiene todas las bandas y SCL requeridas.')
    resolution = 20
    width = math.ceil((bbox[2] - bbox[0]) * 111320 * math.cos(math.radians((bbox[1] + bbox[3]) / 2)) / resolution)
    height = math.ceil((bbox[3] - bbox[1]) * 111320 / resolution)
    transform = from_bounds(*bbox, width, height)
    bands = {key: read_band(scene['assets'][key], bbox, transform, width, height, categorical=key == 'scl') for key in required}
    # SCL: vegetation, bare soils, water, unclassified. Reject cloud shadow, clouds, cirrus, snow, NoData.
    valid = np.isin(bands['scl'], [4, 5, 6, 7])
    valid &= np.logical_and.reduce([np.isfinite(bands[k]) for k in required])
    if not valid.any():
        raise ValueError('La máscara SCL no deja píxeles utilizables sobre Foresta.')
    indices = {'NDVI': normalized_difference(bands['nir'], bands['red'], valid),
        'NDMI': normalized_difference(bands['nir'], bands['swir16'], valid),
        'NBR': normalized_difference(bands['nir'], bands['swir22'], valid)}
    digest = hashlib.sha256((scene['id'] + str(bbox) + str(resolution) + 'radiometry-scl-v1').encode()).hexdigest()
    # Each refresh has its own artifacts; publish only after all products are ready.
    row = None
    if not row:
        row = Dataset.objects.create(name=f'Sentinel-2 L2A · {scene["datetime"][:10]}', kind='SATELLITE', active=False,
            source='Copernicus Sentinel-2 / Earth Search COG', source_url='https://earth-search.aws.element84.com/v1/',
            acquired_at=datetime.fromisoformat(scene['datetime'].replace('Z', '+00:00')), bbox=bbox, resolution_m=resolution,
            license='Copernicus Sentinel data, free/full/open access; Earth Search service terms apply', checksum=digest,
            metadata={'scene_id': scene['id'], 'cloud_cover_scene': scene['cloud_cover'],
                'valid_fraction_aoi': round(float(valid.mean()), 4), 'products': ['TRUE_COLOR', 'FALSE_COLOR', 'NDVI', 'NDMI', 'NBR'],
                'native_resolution_m': {'RGB_NIR': 10, 'SWIR_SCL': 20}, 'radiometry': 'STAC raster:bands scale/offset',
                'cloud_mask': 'SCL valid classes 4,5,6,7; other classes transparent',
                'limitations': 'Índices espectrales, no diagnóstico de combustible ni severidad de incendio validada.'})
    root = artifact_path(f'datasets/{row.pk}')
    root.mkdir(parents=True, exist_ok=True)
    alpha = valid.astype('uint8') * 255
    for product, keys in [('TRUE_COLOR', ['red', 'green', 'blue']), ('FALSE_COLOR', ['nir', 'red', 'green'])]:
        rgb = np.stack([np.clip(bands[k] / .3, 0, 1) ** (1 / 2.2) for k in keys], axis=-1)
        image = np.dstack([np.nan_to_num(rgb * 255).astype('uint8'), alpha])
        Image.fromarray(image).save(root / f'{product}.png')
    statistics = {}
    for product, array in indices.items():
        unit = np.clip((array + 1) / 2, 0, 1)
        rgba = np.stack([220 * (1 - unit), 75 + 125 * unit, 70 + 10 * unit, np.where(np.isfinite(array), 255, 0)], axis=-1)
        Image.fromarray(np.nan_to_num(rgba).astype('uint8')).save(root / f'{product}.png')
        statistics[product] = {'mean': round(float(np.nanmean(array)), 4), 'min': round(float(np.nanmin(array)), 4),
            'max': round(float(np.nanmax(array)), 4)}
    np.savez_compressed(root / 'indices.npz', **indices, valid=valid, bbox=np.asarray(bbox))
    # A small AOI PNG is a bounded image (not a full source raster). Larger orthomosaics use a tile pipeline.
    row.metadata.update(statistics=statistics, width=width, height=height)
    job.refresh_from_db(fields=['cancel_requested'])
    row.active = not job.cancel_requested
    row.save(update_fields=['metadata', 'active'])
    job.dataset = row
    job.save(update_fields=['dataset'])
    result = {'method': 'Reflectancia L2A + SCL · índices de diferencia normalizada', 'dataset_id': str(row.pk),
        'acquired_at': row.acquired_at.isoformat(), 'summary': {'valid_percent': round(float(valid.mean()) * 100, 1)},
        'statistics': statistics, 'resolution_m': resolution,
        'limitations': [row.metadata['limitations'], 'No calcular dNBR sin dos escenas alineadas y válidas en las mismas celdas.'], 'layers': {}}
    save_json(f'jobs/{job.pk}/result.json.gz', result)
    return {k: v for k, v in result.items() if k != 'layers'}
