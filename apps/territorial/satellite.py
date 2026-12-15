"""Real Sentinel-2 L2A COG processing, bounded to Foresta, with explicit radiometry/SCL."""
import math
from datetime import datetime
from urllib.parse import urlparse

from .conf import DEFAULT_BBOX
from .models import Dataset
from .worker_db import refresh_worker_connections
from .processing import artifact_path, save_json

ALLOWED_COG_HOSTS = {'sentinel-cogs.s3.us-west-2.amazonaws.com', 'sentinel-cogs.s3.amazonaws.com',
    'e84-earth-search-sentinel-data.s3.us-west-2.amazonaws.com', 'e84-earth-search-sentinel-data.s3.amazonaws.com'}


def read_band(asset, bbox, transform, width, height, *, categorical=False, offset_applied=False):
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
    return surface_reflectance(target, asset, offset_applied=offset_applied)


def surface_reflectance(data, asset, *, offset_applied=False):
    bands = asset.get('raster:bands', [])
    if not bands or 'scale' not in bands[0]:
        raise ValueError('El catálogo no declara escala radiométrica; no se asumen reflectancias.')
    band = bands[0]
    # Some Earth Search COG items retain raster:bands.offset=-0.1 even when
    # their explicit item flag says the BOA offset was already applied.
    return data * band['scale'] + (0 if offset_applied else band.get('offset', 0))


REQUIRED_BANDS = ['red', 'green', 'blue', 'nir', 'swir16', 'swir22', 'scl']


def usable_pixels(bands, required=None):
    import numpy as np
    valid = np.isin(bands['scl'], [4, 5, 6, 7])
    for key in required or REQUIRED_BANDS:
        valid &= np.isfinite(bands[key])
        if key != 'scl':
            # Negative surface reflectance is not suitable for these ratio indices.
            # Exclude it rather than clipping extreme index values into a valid range.
            valid &= bands[key] >= 0
    return valid


def select_scene(scenes, bbox, transform, width, height):
    """Rank actual clear AOI pixels, never whole-tile cloud percentages."""
    import numpy as np
    from rasterio.errors import RasterioIOError
    from .providers import ProviderUnavailable

    best, best_scl, best_count = None, None, 0
    diagnostics = []
    for scene in sorted(scenes, key=lambda item: item['cloud_cover']):
        if any(key not in scene['assets'] for key in REQUIRED_BANDS):
            diagnostics.append({'scene_id': scene['id'], 'error': 'Faltan bandas o SCL'})
            continue
        try:
            scl = read_band(scene['assets']['scl'], bbox, transform, width, height, categorical=True)
        except (RasterioIOError, ProviderUnavailable, ValueError):
            diagnostics.append({'scene_id': scene['id'], 'error': 'No se pudo leer SCL'})
            continue
        values, counts = np.unique(scl[np.isfinite(scl)], return_counts=True)
        count = int(np.isin(scl, [4, 5, 6, 7]).sum())
        diagnostics.append({'scene_id': scene['id'], 'cloud_cover_scene': scene['cloud_cover'],
            'usable_percent_aoi': round(100 * count / scl.size, 2),
            'coverage_percent_aoi': round(100 * float(np.isfinite(scl).mean()), 2),
            'scl_counts': {str(int(v)): int(n) for v, n in zip(values, counts)}})
        if count > best_count:
            best, best_scl, best_count = scene, scl, count
    if best is None:
        if any('error' in item for item in diagnostics):
            raise ValueError('No se encontró una escena utilizable y no se pudieron comprobar todas las máscaras SCL. Reintenta o elige otra fecha.')
        raise ValueError(f'Las {len(diagnostics)} teselas revisadas dejan 0% de píxeles SCL utilizables sobre Foresta en este intervalo. Elige otra fecha; aumentar la nubosidad máxima no elimina las nubes de la imagen.')
    return best, best_scl, diagnostics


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
    required = REQUIRED_BANDS
    resolution = 20
    width = math.ceil((bbox[2] - bbox[0]) * 111320 * math.cos(math.radians((bbox[1] + bbox[3]) / 2)) / resolution)
    height = math.ceil((bbox[3] - bbox[1]) * 111320 / resolution)
    transform = from_bounds(*bbox, width, height)
    scene, scl, diagnostics = select_scene(scenes, bbox, transform, width, height)
    offset_applied = scene.get('properties', {}).get('earthsearch:boa_offset_applied') is True
    width10, height10 = width * 2, height * 2
    transform10 = from_bounds(*bbox, width10, height10)
    from rasterio.warp import reproject, Resampling

    def resample(array, source_transform, target_transform, target_shape, categorical=False):
        target = np.full(target_shape, np.nan, dtype='float32')
        reproject(array, target, src_transform=source_transform, src_crs='EPSG:4326', src_nodata=np.nan,
            dst_transform=target_transform, dst_crs='EPSG:4326', dst_nodata=np.nan,
            resampling=Resampling.nearest if categorical else Resampling.bilinear)
        return target

    # Read the original 10 m optical bands directly at the fine grid, never enlarge a 20 m PNG.
    fine_keys = ['red', 'green', 'blue', 'nir']
    bands10 = {key: read_band(scene['assets'][key], bbox, transform10, width10, height10,
        offset_applied=offset_applied) for key in fine_keys}
    bands10['scl'] = resample(scl, transform, transform10, (height10, width10), categorical=True)
    valid10 = usable_pixels(bands10, required=fine_keys + ['scl'])
    bands20 = {key: read_band(scene['assets'][key], bbox, transform, width, height,
        offset_applied=offset_applied) for key in ['swir16', 'swir22']}
    bands20['nir'] = resample(bands10['nir'], transform10, transform, (height, width))
    bands20['scl'] = scl
    valid20 = usable_pixels(bands20, required=['nir', 'swir16', 'swir22', 'scl'])
    if not valid10.any() or not valid20.any():
        raise ValueError('Las bandas ópticas no tienen reflectancias válidas coincidentes para todos los productos sobre Foresta.')
    indices = {'NDVI': normalized_difference(bands10['nir'], bands10['red'], valid10),
        'NDMI': normalized_difference(bands20['nir'], bands20['swir16'], valid20),
        'NBR': normalized_difference(bands20['nir'], bands20['swir22'], valid20)}
    product_metadata = {key: {'resolution_m': 10 if key in ['TRUE_COLOR','FALSE_COLOR','NDVI'] else 20,
        'width': width10 if key in ['TRUE_COLOR','FALSE_COLOR','NDVI'] else width,
        'height': height10 if key in ['TRUE_COLOR','FALSE_COLOR','NDVI'] else height,
        'valid_fraction_aoi': round(float((valid10 if key in ['TRUE_COLOR','FALSE_COLOR','NDVI'] else valid20).mean()), 4)}
        for key in ['TRUE_COLOR','FALSE_COLOR','NDVI','NDMI','NBR']}
    digest = hashlib.sha256((scene['id'] + str(bbox) + 'native-10m-20m-scl-v4').encode()).hexdigest()
    # Each refresh has its own artifacts; publish only after all products are ready.
    row = None
    if not row:
        refresh_worker_connections()
        row = Dataset.objects.create(name=f'Sentinel-2 L2A · {scene["datetime"][:10]}', kind='SATELLITE', active=False,
            source='Copernicus Sentinel-2 / Earth Search COG', source_url='https://earth-search.aws.element84.com/v1/',
            acquired_at=datetime.fromisoformat(scene['datetime'].replace('Z', '+00:00')), bbox=bbox, resolution_m=10,
            license='Copernicus Sentinel data, free/full/open access; Earth Search service terms apply', checksum=digest,
            metadata={'selection_method': 'Máximo número de píxeles SCL utilizables sobre el recorte',
                'scl_candidates': diagnostics, 'scene_id': scene['id'], 'cloud_cover_scene': scene['cloud_cover'],
                'satellite_products_version': 4, 'product_metadata': product_metadata,
                'valid_fraction_aoi': round(float(valid10.mean()), 4), 'products': ['TRUE_COLOR', 'FALSE_COLOR', 'NDVI', 'NDMI', 'NBR'],
                'native_resolution_m': {'RGB_NIR': 10, 'SWIR_SCL': 20},
                'radiometry': 'STAC scale; BOA offset no repetido cuando earthsearch:boa_offset_applied=true',
                'boa_offset_already_applied': offset_applied,
                'cloud_mask': 'SCL nativa 20 m; nearest a 10 m, sin detalle adicional. Clases 4,5,6,7 + reflectancias finitas no negativas',
                'limitations': 'Índices espectrales, no diagnóstico de combustible ni severidad de incendio validada.'})
    root = artifact_path(f'datasets/{row.pk}')
    root.mkdir(parents=True, exist_ok=True)
    alpha = valid10.astype('uint8') * 255
    for product, keys in [('TRUE_COLOR', ['red', 'green', 'blue']), ('FALSE_COLOR', ['nir', 'red', 'green'])]:
        rgb = np.stack([np.clip(bands10[k] / .3, 0, 1) ** (1 / 2.2) for k in keys], axis=-1)
        image = np.dstack([np.nan_to_num(rgb * 255).astype('uint8'), alpha])
        Image.fromarray(image).save(root / f'{product}.png')
    statistics = {}
    for product, array in indices.items():
        unit = np.clip((array + 1) / 2, 0, 1)
        rgba = np.stack([220 * (1 - unit), 75 + 125 * unit, 70 + 10 * unit, np.where(np.isfinite(array), 255, 0)], axis=-1)
        Image.fromarray(np.nan_to_num(rgba).astype('uint8')).save(root / f'{product}.png')
        statistics[product] = {'mean': round(float(np.nanmean(array)), 4), 'min': round(float(np.nanmin(array)), 4),
            'max': round(float(np.nanmax(array)), 4)}
    np.savez_compressed(root / 'indices.npz', **indices, valid=valid20, valid_10m=valid10, valid_20m=valid20,
        transform_10m=np.asarray(tuple(transform10)), transform_20m=np.asarray(tuple(transform)), bbox=np.asarray(bbox))
    # A small AOI PNG is a bounded image (not a full source raster). Larger orthomosaics use a tile pipeline.
    row.metadata.update(statistics=statistics, width=width10, height=height10)
    refresh_worker_connections()
    job.refresh_from_db(fields=['cancel_requested'])
    row.active = not job.cancel_requested
    row.save(update_fields=['metadata', 'active'])
    job.dataset = row
    job.save(update_fields=['dataset'])
    result = {'satellite_products_version': 4, 'product_metadata': product_metadata, 'method': 'Reflectancia L2A + SCL · índices de diferencia normalizada', 'dataset_id': str(row.pk),
        'acquired_at': row.acquired_at.isoformat(), 'summary': {'valid_percent': round(float(valid10.mean()) * 100, 1)},
        'statistics': statistics, 'resolution_m': 10,
        'limitations': [row.metadata['limitations'], 'No calcular dNBR sin dos escenas alineadas y válidas en las mismas celdas.'], 'layers': {}}
    save_json(f'jobs/{job.pk}/result.json.gz', result)
    return {k: v for k, v in result.items() if k != 'layers'}
