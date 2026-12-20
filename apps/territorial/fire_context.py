"""Observed inputs for a training grid. NDVI labels are drafts, never fuel models."""
import math

from .terrain import artifact_path, elevation, grid_for


def ring_location(ring, lon, lat):
    """Return 0 outside, 1 on the boundary, and 2 inside a closed ring."""
    inside = False
    for start, end in zip(ring, ring[1:]):
        x1, y1 = start[:2]
        x2, y2 = end[:2]
        cross = (x2 - x1) * (lat - y1) - (y2 - y1) * (lon - x1)
        if cross == 0 and min(x1, x2) <= lon <= max(x1, x2) and min(y1, y2) <= lat <= max(y1, y2):
            return 1
        if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return 2 if inside else 0


def mapped_water(polygons, lon, lat):
    for (west, south, east, north), (shell, *holes) in polygons:
        if west <= lon <= east and south <= lat <= north:
            if ring_location(shell, lon, lat) and all(ring_location(hole, lon, lat) != 2 for hole in holes):
                return True
    return False


def ndvi_source(satellite):
    path = artifact_path(f'datasets/{satellite.pk}/indices.npz')
    if path.is_file():
        try:
            import numpy as np
        except ModuleNotFoundError as exc:
            if exc.name != 'numpy':
                raise
        else:
            with np.load(path) as arrays:
                ndvi = arrays['NDVI']
                bounds = arrays['bbox'].tolist()
            height, width = ndvi.shape
            return bounds, width, height, lambda col, row: float(ndvi[row, col]), 'numerical'

    # Version 4 publishes NDVI as RGBA. Alpha marks valid pixels and red is
    # floor(220 * (1 - (NDVI + 1) / 2)). Use the center of that color bin.
    from PIL import Image

    if satellite.metadata.get('satellite_products_version') != 4:
        raise ValueError('La escena no tiene un NDVI compatible con el borrador. Elige otra escena o clasifica manualmente.')
    with Image.open(artifact_path(f'datasets/{satellite.pk}/NDVI.png')) as image:
        if image.mode != 'RGBA' or image.width * image.height > 2_000_000:
            raise ValueError('La imagen NDVI no es compatible con el borrador.')
        width, height = image.size
        pixels = image.load()

    def sample(col, row):
        red, _, _, alpha = pixels[col, row]
        return 1 - (red + .5) / 110 if alpha == 255 else math.nan

    return satellite.bbox, width, height, sample, 'display'


def build_context(dem, satellite=None, *, bbox=None, resolution=60):
    from .extent import territory_bbox
    bbox = bbox or territory_bbox()
    west, south, east, north = bbox
    resolution = max(60, resolution, dem.resolution_m or 60)
    width_m = (east-west)*111320*math.cos(math.radians((north+south)/2))
    height_m = (north-south)*111320
    cols, rows = max(2, math.ceil(width_m/resolution)), max(2, math.ceil(height_m/resolution))
    if rows*cols > 25000:
        raise ValueError('El recorte supera 25.000 celdas; reduce el territorio o usa un DEM menos detallado.')
    terrain = grid_for(dem)
    heights = []
    classes = []  # 0 unknown, 1 mapped water, 2 medium NDVI, 3 high NDVI, 4 low positive NDVI
    sample = None
    method = 'Sin Sentinel: clasificación manual sobre el terreno y el agua cartografiada.'
    if satellite:
        bounds, width, height, sample, source = ndvi_source(satellite)
        method = 'Umbrales NDVI: 0–0,2 baja señal; 0,2–0,5 vegetación media; ≥0,5 alta. No distingue pastizal, matorral ni árboles.'
        if source == 'display':
            method += ' NDVI estimado del color de la imagen importada. Los valores cercanos a un umbral pueden cambiar de clase.'
    from .water import water_features
    water = water_features()
    polygons = []
    for feature in water:
        geometry = feature['geometry']
        coordinates = geometry['coordinates']
        for polygon in [coordinates] if geometry['type'] == 'Polygon' else coordinates:
            longs, lats = zip(*(point[:2] for point in polygon[0]))
            polygons.append(((min(longs), min(lats), max(longs), max(lats)), polygon))
    counts = {str(i): 0 for i in range(5)}
    for row in range(rows):
        lat = north-(row+.5)*(north-south)/rows
        for col in range(cols):
            lon = west+(col+.5)*(east-west)/cols
            z = elevation(terrain, lon, lat)
            heights.append(round(z, 2) if z is not None else None)
            code = 0
            if sample is not None and bounds[0] <= lon < bounds[2] and bounds[1] < lat <= bounds[3]:
                c = min(width-1, int((lon-bounds[0])/(bounds[2]-bounds[0])*width))
                r = min(height-1, int((bounds[3]-lat)/(bounds[3]-bounds[1])*height))
                value = sample(c, r)
                if math.isfinite(value) and 0 <= value <= 1:
                    code = 3 if value >= .5 else 2 if value >= .2 else 4
            if mapped_water(polygons, lon, lat):
                code = 1
            classes.append(code)
            counts[str(code)] += 1
    return {'bbox': bbox, 'rows': rows, 'cols': cols, 'dx_m': width_m/cols, 'dy_m': height_m/rows,
        'elevations': heights, 'classes': classes, 'class_counts': counts,
        'dem_id': str(dem.pk), 'dem_resolution_m': dem.resolution_m, 'dem_source': dem.source,
        'satellite_id': str(satellite.pk) if satellite else None,
        'satellite_date': satellite.acquired_at.isoformat() if satellite and satellite.acquired_at else None,
        'draft': True, 'water_polygons':len(water),
        'classification_method': method,
        'limitations': 'NoData y NDVI negativo quedan desconocidos; no equivalen a suelo sin combustible. Agua cartografiada no verificada en campo. DSM incluye vegetación. No es un modelo de combustible.'}
