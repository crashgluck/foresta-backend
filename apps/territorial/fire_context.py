"""Observed inputs for a training grid. NDVI labels are drafts, never fuel models."""
import math

from .terrain import artifact_path, elevation, grid_for


def build_context(dem, satellite=None, *, bbox=None, resolution=60):
    import numpy as np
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
    ndvi = None
    bounds = None
    if satellite:
        with np.load(artifact_path(f'datasets/{satellite.pk}/indices.npz')) as arrays:
            ndvi = arrays['NDVI'].copy()
            bounds = arrays['bbox'].tolist()
    from .water import water_features
    from shapely.geometry import shape, Point
    water = [shape(f['geometry']) for f in water_features()]
    counts = {str(i): 0 for i in range(5)}
    for row in range(rows):
        lat = north-(row+.5)*(north-south)/rows
        for col in range(cols):
            lon = west+(col+.5)*(east-west)/cols
            z = elevation(terrain, lon, lat)
            heights.append(round(z, 2) if z is not None else None)
            code = 0
            if ndvi is not None and bounds[0] <= lon < bounds[2] and bounds[1] < lat <= bounds[3]:
                c = min(ndvi.shape[1]-1, int((lon-bounds[0])/(bounds[2]-bounds[0])*ndvi.shape[1]))
                r = min(ndvi.shape[0]-1, int((bounds[3]-lat)/(bounds[3]-bounds[1])*ndvi.shape[0]))
                value = float(ndvi[r,c])
                if math.isfinite(value) and 0 <= value <= 1:
                    code = 3 if value >= .5 else 2 if value >= .2 else 4
            if any(poly.covers(Point(lon,lat)) for poly in water):
                code = 1
            classes.append(code)
            counts[str(code)] += 1
    return {'bbox': bbox, 'rows': rows, 'cols': cols, 'dx_m': width_m/cols, 'dy_m': height_m/rows,
        'elevations': heights, 'classes': classes, 'class_counts': counts,
        'dem_id': str(dem.pk), 'dem_resolution_m': dem.resolution_m, 'dem_source': dem.source,
        'satellite_id': str(satellite.pk) if satellite else None,
        'satellite_date': satellite.acquired_at.isoformat() if satellite and satellite.acquired_at else None,
        'draft': True, 'water_polygons':len(water),
        'classification_method': 'Umbrales NDVI: 0–0,2 baja señal; 0,2–0,5 vegetación media; ≥0,5 alta. No distingue pastizal, matorral ni árboles.',
        'limitations': 'NoData y NDVI negativo quedan desconocidos; no equivalen a suelo sin combustible. Agua cartografiada no verificada en campo. DSM incluye vegetación. No es un modelo de combustible.'}
