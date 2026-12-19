"""Optional raster worker. Imports native dependencies only when a command runs."""
import gzip
import hashlib
import json
import math
from datetime import datetime, timezone as dt_timezone
from pathlib import Path

from django.utils import timezone

from .conf import data_root
from .models import Dataset
from .worker_db import refresh_worker_connections
from .terrain import artifact_path


def save_json(relative, value):
    path = artifact_path(relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    with gzip.open(temp, 'wt', encoding='utf-8') as handle:
        json.dump(value, handle, allow_nan=False, separators=(',', ':'))
    temp.replace(path)
    return relative


def ingest_raster(source_path, *, name, kind='DEM', source='Levantamiento local', source_url='', bbox=None,
        resolution_m=30, vertical_datum='Sin especificar', license_label='', acquired_at=None):
    import numpy as np
    import rasterio
    from rasterio.warp import reproject, transform_bounds, Resampling
    from rasterio.transform import from_bounds
    from rasterio.windows import from_bounds as window_from_bounds

    if resolution_m < 0.05:
        raise ValueError('Resolución mínima 5 cm.')
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_HTTP_CONNECTTIMEOUT=10,
            GDAL_HTTP_TIMEOUT=30, GDAL_HTTP_MAX_RETRY=1, GDAL_PAM_ENABLED='NO'), rasterio.open(source_path, driver='GTiff') as src:
        if not src.crs:
            raise ValueError('El raster no declara CRS; asígnalo explícitamente en QGIS antes de importar.')
        if src.count < 1 or max(src.width, src.height) > 200000:
            raise ValueError('Dimensiones raster no admitidas.')
        extent = list(transform_bounds(src.crs, 'EPSG:4326', *src.bounds, densify_pts=21))
        if bbox:
            extent = [max(extent[0], bbox[0]), max(extent[1], bbox[1]), min(extent[2], bbox[2]), min(extent[3], bbox[3])]
        if extent[0] >= extent[2] or extent[1] >= extent[3]:
            raise ValueError('El raster no intersecta el territorio solicitado.')
        center_lat = (extent[1] + extent[3]) / 2
        width = math.ceil((extent[2] - extent[0]) * 111320 * math.cos(math.radians(center_lat)) / resolution_m) + 1
        height = math.ceil((extent[3] - extent[1]) * 111320 / resolution_m) + 1
        if width * height > 2_000_000:
            raise ValueError('Máximo 2 millones de celdas por importación; recorta o aumenta resolución.')
        transform = from_bounds(*extent, width, height)
        destination = np.full((height, width), np.nan, dtype='float32')
        # Read only an intersecting window, including a two-pixel interpolation margin.
        crop = transform_bounds('EPSG:4326', src.crs, *extent, densify_pts=21)
        from rasterio.windows import Window
        requested = window_from_bounds(*crop, src.transform)
        col0, row0 = max(0, math.floor(requested.col_off) - 2), max(0, math.floor(requested.row_off) - 2)
        col1 = min(src.width, math.ceil(requested.col_off + requested.width) + 2)
        row1 = min(src.height, math.ceil(requested.row_off + requested.height) + 2)
        window = Window(col0, row0, col1 - col0, row1 - row0)
        source_data = src.read(1, window=window, masked=True).astype('float32').filled(np.nan)
        reproject(source_data, destination, src_transform=src.window_transform(window), src_crs=src.crs,
            src_nodata=np.nan, dst_transform=transform, dst_crs='EPSG:4326', dst_nodata=np.nan, resampling=Resampling.bilinear)
        if not np.isfinite(destination).all():
            raise ValueError('El recorte contiene NoData. Selecciona cobertura completa; no se rellenan huecos con terreno inventado.')
        if np.min(destination) < -500 or np.max(destination) > 9000:
            raise ValueError('Elevaciones incompatibles con metros; revisa unidades verticales.')
        # Heightmap bbox references sample centers, not pixel outer edges.
        west, north = transform * (0.5, 0.5)
        east, south = transform * (width - 0.5, height - 0.5)
        values = np.round(destination, 2)
        digest = hashlib.sha256(values.tobytes() + str((extent, src.crs, kind, vertical_datum)).encode()).hexdigest()
        refresh_worker_connections()
        existing = Dataset.objects.filter(checksum=digest).first()
        if existing:
            prepare_hillshade(existing)
            return existing
        row = Dataset.objects.create(name=name, kind=kind, source=source, source_url=source_url, active=False,
            acquired_at=acquired_at, bbox=[west, south, east, north], resolution_m=resolution_m,
            vertical_datum=vertical_datum, license=license_label, checksum=digest,
            metadata={'source_crs': str(src.crs), 'source_resolution': list(src.res), 'width': width, 'height': height,
                'min_elevation_m': float(values.min()), 'max_elevation_m': float(values.max()),
                'source_nodata': str(src.nodata), 'units': 'm', 'height_reference': 'sample-centers',
                'limitations': 'DSM satelital: incluye dosel/edificaciones. Cotas con datum declarado; no son levantamiento de obra.'})
        row.artifact = save_json(f'datasets/{row.pk}/heightmap.json.gz', {
            'bbox': row.bbox, 'width': width, 'height': height, 'values': values.ravel().tolist()})
        refresh_worker_connections()
        row.save(update_fields=['artifact'])
        prepare_hillshade(row)
        return row


def prepare_hillshade(dataset):
    import numpy as np
    from PIL import Image
    from .terrain import grid_for
    grid = grid_for(dataset)
    west, south, east, north = grid['bbox']
    dx = (east - west) * 111320 * math.cos(math.radians((south + north) / 2)) / (grid['width'] - 1)
    dy = (north - south) * 111320 / (grid['height'] - 1)
    dem = np.asarray(grid['values'], dtype=float).reshape(grid['height'], grid['width'])
    south_gradient, east_gradient = np.gradient(dem, dy, dx)
    # Sun from NW, 45 degrees altitude; metric surface normals from the real DSM.
    light = (-east_gradient * -.5 + south_gradient * .5 + math.sqrt(.5)) / np.sqrt(1 + east_gradient**2 + south_gradient**2)
    shade = (45 + 180 * np.clip(light, 0, 1)).astype('uint8')
    Image.fromarray(shade).save(artifact_path(f'datasets/{dataset.pk}/HILLSHADE.png'))


def metric_grid(dataset, resolution_m=None):
    import numpy as np
    from rasterio.warp import reproject, transform_bounds, Resampling
    from rasterio.transform import from_bounds
    from .terrain import grid_for

    grid = grid_for(dataset)
    dx = max(resolution_m or 30, dataset.resolution_m or 30)
    west, south, east, north = grid['bbox']
    # Grid stores sample centers. Expand half a sample to recover pixel boundaries.
    sx, sy = (east - west) / (grid['width'] - 1), (north - south) / (grid['height'] - 1)
    src_transform = from_bounds(west - sx / 2, south - sy / 2, east + sx / 2, north + sy / 2, grid['width'], grid['height'])
    projected = transform_bounds('EPSG:4326', 'EPSG:32719', west, south, east, north, densify_pts=21)
    width, height = math.floor((projected[2] - projected[0]) / dx), math.floor((projected[3] - projected[1]) / dx)
    if width * height > 1_000_000:
        raise ValueError('Área demasiado extensa para esta resolución. Máximo 1 millón de celdas.')
    transform = from_bounds(projected[0], projected[1], projected[0] + width * dx, projected[1] + height * dx, width, height)
    destination = np.full((height, width), np.nan)
    reproject(np.asarray(grid['values']).reshape(grid['height'], grid['width']), destination,
        src_transform=src_transform, src_crs='EPSG:4326', dst_transform=transform, dst_crs='EPSG:32719',
        dst_nodata=np.nan, resampling=Resampling.bilinear)
    # UTM rotation leaves only a narrow edge without data; trim, never extrapolate.
    row0, row1, col0, col1 = 0, height, 0, width
    while not np.isfinite(destination[row0:row1, col0:col1]).all():
        if row1 - row0 < 4 or col1 - col0 < 4:
            raise ValueError('Cobertura insuficiente al reproyectar.')
        row0 += 1; row1 -= 1; col0 += 1; col1 -= 1
    from affine import Affine
    transform = transform * Affine.translation(col0, row0)
    return destination[row0:row1, col0:col1], transform, dx


def polygonize(array, transform, *, exclude=(), min_cells=1):
    import numpy as np
    from rasterio.features import shapes
    from pyproj import Transformer
    from shapely.geometry import shape, mapping
    from shapely.ops import transform as transform_geometry

    project = Transformer.from_crs('EPSG:32719', 'EPSG:4326', always_xy=True).transform
    mask = ~np.isin(array, list(exclude))
    output = []
    for geometry, value in shapes(array.astype('int32'), mask=mask, transform=transform):
        polygon = shape(geometry)
        if polygon.area < min_cells * abs(transform.a * transform.e):
            continue
        output.append({'type': 'Feature', 'geometry': mapping(transform_geometry(project, polygon.simplify(abs(transform.a) / 3, preserve_topology=True))),
            'properties': {'value': int(value), 'area_m2': round(polygon.area, 2)}})
    return output


def run_hydrology(job):
    import numpy as np
    from pyproj import Transformer
    from shapely.geometry import LineString, shape, mapping
    from shapely.ops import transform as transform_geometry
    from shapely.strtree import STRtree
    from .catalog import geometries
    from .hydrology import d8, potential_volume

    p = job.parameters
    dem, transform, dx = metric_grid(job.dataset, p.get('resolution_m', 30))
    from .water import water_features, water_mask, water_signature
    mapped_water = water_features()
    water_ids = water_mask(mapped_water, dem.shape, transform)
    computed = d8(dem, dx, sinks=water_ids > 0, preserve_depressions=True)
    accumulation = computed['accumulation']
    height, width = dem.shape
    to_geo = Transformer.from_crs('EPSG:32719', 'EPSG:4326', always_xy=True).transform
    to_utm = Transformer.from_crs('EPSG:4326', 'EPSG:32719', always_xy=True).transform
    threshold = p.get('stream_threshold_ha', 5) * 10000
    rainfall, coefficient = p.get('rainfall_mm', 50), p.get('runoff_coefficient', 0.35)
    streams = []
    projected_streams = []
    for row, col in zip(*np.where(accumulation * dx * dx >= threshold)):
        idx = row * width + col
        target = computed['downstream'][idx]
        if target < 0:
            continue
        tr, tc = divmod(int(target), width)
        a, b = transform * (col + .5, row + .5), transform * (tc + .5, tr + .5)
        line = LineString([a, b])
        projected_streams.append(line)
        area = int(accumulation[row, col]) * dx * dx
        streams.append({'type': 'Feature', 'geometry': mapping(transform_geometry(to_geo, line)),
            'properties': {'name': 'Drenaje potencial', 'contributing_area_ha': round(area / 10000, 3),
                'potential_runoff_m3': round(potential_volume(1, area, rainfall, coefficient), 2),
                'rainfall_mm': rainfall, 'runoff_coefficient': coefficient, 'direction': int(computed['direction'][row, col])}})
    # Merge cell edges into directed reaches; preserve junctions and downstream orientation.
    if projected_streams:
        from shapely import line_merge
        from shapely.geometry import MultiLineString
        by_end = {}
        for line, item in zip(projected_streams, streams):
            end = tuple(line.coords[-1])
            previous = by_end.get(end)
            if previous is None or item['properties']['contributing_area_ha'] > previous['properties']['contributing_area_ha']:
                by_end[end] = item
        merged = line_merge(MultiLineString(projected_streams), directed=True)
        projected_streams = [merged] if merged.geom_type == 'LineString' else list(merged.geoms)
        def with_elevations(line):
            points = []
            for x, y in line.coords:
                col, row = ~transform * (x, y)
                points.append((x, y, float(dem[int(row), int(col)])))
            return LineString(points)
        streams = [{'type': 'Feature', 'geometry': mapping(transform_geometry(to_geo, with_elevations(line))),
            'properties': {**by_end[tuple(line.coords[-1])]['properties'],
                'metric_location': 'Extremo aguas abajo del tramo; no caudal ni velocidad.'}} for line in projected_streams]
    if len(streams) > 30000:
        raise ValueError('Demasiados segmentos; aumenta el umbral de drenaje.')
    critical = []
    tree = STRtree(projected_streams) if projected_streams else None
    for road in geometries('roads'):
        geometry = transform_geometry(to_utm, shape(road['geometry']))
        if tree is None:
            continue
        for index in tree.query(geometry, predicate='intersects'):
            crossing = geometry.intersection(projected_streams[index])
            point = crossing if crossing.geom_type == 'Point' else crossing.representative_point()
            critical.append({'type': 'Feature', 'geometry': mapping(transform_geometry(to_geo, point)),
                'properties': {'name': road['properties']['name'], 'road_id': road['id'],
                    'classification': 'Intersección preliminar drenaje–camino',
                    'road_validation': road['properties'].get('validation', 'INVENTORY'),
                    'potential_runoff_m3': streams[index]['properties']['potential_runoff_m3']}})
    # Continuous source-to-terminal trajectories, never restarted at each reach.
    flat_down = computed['downstream']
    active = (accumulation.ravel() * dx * dx >= threshold) & (flat_down >= 0)
    incoming = np.bincount(flat_down[active], minlength=dem.size)
    heads = np.flatnonzero(active & (incoming == 0))
    trajectories, destinations = [], []
    for head in heads:
        ids = [int(head)]
        while flat_down[ids[-1]] >= 0:
            ids.append(int(flat_down[ids[-1]]))
        if len(ids) < 2:
            continue
        coords = []
        for cell in ids:
            row, col = divmod(cell, width)
            x, y = transform * (col + .5, row + .5)
            lng, lat = to_geo(x, y)
            coords.append([lng, lat, float(dem[row, col])])
        if any(b[2] > a[2] + 1e-7 for a, b in zip(coords, coords[1:])):
            raise ValueError('Trayectoria ascendente rechazada; revisar DEM y dirección.')
        row, col = divmod(ids[-1], width)
        water_id = int(water_ids[row, col])
        endpoint = 'waterbody' if water_id else 'dem_boundary' if row in [0,height-1] or col in [0,width-1] else 'unresolved_depression'
        name = mapped_water[water_id-1]['properties'].get('name', 'Agua cartografiada') if water_id else 'Borde del DEM' if endpoint == 'dem_boundary' else 'Depresión sin conexión resuelta'
        properties = {'name': name, 'destination_type': endpoint, 'steps': len(ids)-1, 'uphill_edges': 0,
            'source': 'OpenStreetMap / cartografía de agua' if water_id else 'DEM original; sin conexión forzada',
            'limitations': 'Llegada topográfica potencial; no nivel, caudal ni capacidad de retención.'}
        trajectories.append({'type':'Feature','geometry':{'type':'LineString','coordinates':coords},'properties':properties})
    trajectories.sort(key=lambda f:(f['properties']['destination_type'] != 'waterbody', -f['properties']['steps']))
    trajectories = trajectories[:80]
    for item in trajectories:
        destinations.append({'type':'Feature','geometry':{'type':'Point','coordinates':item['geometry']['coordinates'][-1]},'properties':item['properties']})

    # Labels are outlet cell IDs. Every basin includes upstream territory inside the buffered DEM.
    basins = polygonize(computed['basin'], transform, min_cells=max(5, math.ceil(threshold / (dx * dx))))
    slopes = np.digitize(computed['slope_deg'], [5, 15, 30, 45]).astype('int32')
    slope_features = polygonize(slopes, transform, min_cells=9)
    aspect = np.where(np.isfinite(computed['aspect_deg']), (computed['aspect_deg'] // 45).astype(float), -1).astype('int32')
    aspect_features = polygonize(aspect, transform, min_cells=9)
    accumulation_classes = np.digitize(accumulation * dx * dx / 10000, [1, 5, 25, 100]).astype('int32')
    accumulation_features = polygonize(accumulation_classes, transform, exclude=[0], min_cells=9)
    for feature in accumulation_features:
        feature['properties'].update(name='Área contribuyente acumulada',
            contributing_area_class=['<1 ha', '1–5 ha', '5–25 ha', '25–100 ha', '≥100 ha'][feature['properties']['value']],
            interpretation='Área que drena hacia la celda; no agua embalsada ni caudal.')
    depression_classes = np.digitize(computed['fill_depth_m'], [.25, 1, 2]).astype('int32')
    depressions = polygonize(depression_classes, transform, exclude=[0], min_cells=4)
    for feature in depressions:
        feature['properties'].update(name='Depresión del DEM a revisar',
            fill_depth_class=['<0.25 m', '0.25–1 m', '1–2 m', '≥2 m'][feature['properties']['value']],
            interpretation='Relleno algorítmico del DEM; no profundidad de inundación ni obstrucción confirmada.')
    # Persist numerical arrays for audit/re-analysis, never return the full raster to the browser.
    path = artifact_path(f'jobs/{job.pk}/analysis.npz')
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(path, **{k: v for k, v in computed.items() if isinstance(v, np.ndarray)}, dem=dem,
        transform=np.asarray(tuple(transform)), resolution_m=dx)
    erosion = ((computed['slope_deg'] > 15) & (accumulation * dx * dx > threshold / 2)).astype('int32')
    result = {'hydrology_products_version': 6, 'water_signature': water_signature(), 'method': 'D8 sobre DEM original · depresiones y agua preservadas / EPSG:32719', 'resolution_m': dx, 'rainfall_mm': rainfall,
        'runoff_coefficient': coefficient, 'stream_threshold_ha': p.get('stream_threshold_ha', 5),
        'boundary_condition': 'Cuencas truncadas al borde del DEM; contribución exterior a este recorte desconocida.',
        'summary': {'cells': int(dem.size), 'outlet_total_cells': computed['outlet_total_cells'],
            'streams': len(streams), 'water_polygons': len(mapped_water), 'continuous_paths': len(trajectories), 'paths_to_water': sum(f['properties']['destination_type']=='waterbody' for f in trajectories), 'uphill_edges': 0, 'basins': len(basins), 'road_crossings': len(critical),
            'max_fill_m': round(float(computed['fill_depth_m'].max()), 2)},
        'limitations': ['Escurrimiento topográfico potencial; no simulación hidráulica.',
            'El volumen C·P·A no estima caudal, profundidad, velocidad ni inundación.',
            'DEM/DSM no resuelve alcantarillas, canales pequeños ni vegetación permeable.',
            'Intersecciones y erosión son candidatos para inspección en terreno.'],
        'layers': {key: {'type': 'FeatureCollection', 'features': value} for key, value in {
            'streams': streams, 'basins': basins, 'critical': critical, 'slope': slope_features, 'aspect': aspect_features,
            'accumulation': accumulation_features, 'depressions': depressions, 'flowpaths': trajectories, 'waterbodies': mapped_water, 'destinations': destinations,
            'erosion': polygonize(erosion, transform, exclude=[0], min_cells=4)}.items()}}
    save_json(f'jobs/{job.pk}/result.json.gz', result)
    return {key: value for key, value in result.items() if key != 'layers'}


def run_viewshed(job):
    import numpy as np
    from pyproj import Transformer
    from .hydrology import viewshed

    p = job.parameters
    dem, transform, dx = metric_grid(job.dataset, max(60, p.get('resolution_m', 60)))
    to_utm = Transformer.from_crs('EPSG:4326', 'EPSG:32719', always_xy=True)
    combined = np.full(dem.shape, 255, dtype=np.uint8)
    for observer in p['observers']:
        x, y = to_utm.transform(*observer['position'])
        col, row = ~transform * (x, y)
        visible = viewshed(dem, (int(row), int(col)), dx, height_m=observer['height_m'],
            target_height_m=p.get('target_height_m', 0), radius_m=p.get('radius_m', 2000),
            heading_deg=observer.get('heading_deg', 0), fov_deg=observer.get('fov_deg', 360))
        combined[(visible == 0) & (combined == 255)] = 0
        combined[visible == 1] = 1
    result = {'method': 'Línea de visión raster con curvatura terrestre y refracción 0.13', 'resolution_m': dx,
        'summary': {'visible_cells': int((combined == 1).sum()), 'hidden_cells': int((combined == 0).sum())},
        'limitations': ['Cobertura potencial limitada por la resolución del DEM.',
            'No modela óptica, meteorología ni detectabilidad de humo; árboles/edificios no resueltos.'],
        'layers': {'viewshed': {'type': 'FeatureCollection', 'features': polygonize(combined, transform, exclude=[255], min_cells=1)}}}
    save_json(f'jobs/{job.pk}/result.json.gz', result)
    return {key: value for key, value in result.items() if key != 'layers'}


def execute(job):
    if job.kind == 'DOWNLOAD_DEM':
        from .administration import download_dem
        return download_dem(job)
    if job.kind == 'IMPORT_RASTER':
        p = job.parameters
        row = ingest_raster(str(artifact_path(p['upload_artifact'])), name=p['name'], kind=p['kind'],
            source='Levantamiento importado por usuario', resolution_m=p['resolution_m'], vertical_datum=p['vertical_datum'],
            acquired_at=datetime.fromisoformat(p['acquired_at'].replace('Z', '+00:00')) if p.get('acquired_at') else None,
            bbox=p.get('bbox'))
        row.metadata['original_artifact'] = p['upload_artifact']
        refresh_worker_connections()
        row.save(update_fields=['metadata'])
        job.dataset = row
        job.save(update_fields=['dataset'])
        return {'dataset_id': str(row.pk), 'method': 'GeoTIFF → grilla geográfica validada',
            'resolution_m': row.resolution_m, 'limitations': [row.metadata['limitations']]}
    if job.kind == 'SATELLITE':
        from .satellite import run_satellite
        return run_satellite(job)
    if job.kind == 'HYDROLOGY':
        return run_hydrology(job)
    if job.kind == 'VIEWSHED':
        return run_viewshed(job)
    if job.kind == 'ROUTING':
        from .routing import plan_routes
        result = plan_routes(job.parameters, job.dataset)
        save_json(f'jobs/{job.pk}/result.json.gz', result)
        return {k: v for k, v in result.items() if k != 'layers'}
    raise ValueError('Tipo de análisis no implementado.')
