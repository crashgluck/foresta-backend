"""Small authenticated height tiles; no GDAL/NumPy required in HTTP processes."""
import gzip
import json
import math
from functools import lru_cache
from pathlib import Path

from .conf import data_root


def artifact_path(relative):
    root = data_root().resolve()
    result = (root / relative).resolve()
    if not result.is_relative_to(root):
        raise ValueError('Ruta de artefacto inválida.')
    return result


@lru_cache(maxsize=2)
def _read_grid(path, mtime):
    with gzip.open(path, 'rt', encoding='utf-8') as handle:
        return json.load(handle)


def grid_for(dataset):
    path = artifact_path(dataset.artifact)
    return _read_grid(str(path), path.stat().st_mtime_ns)


def elevation(grid, longitude, latitude):
    west, south, east, north = grid['bbox']
    if not west - 1e-10 <= longitude <= east + 1e-10 or not south - 1e-10 <= latitude <= north + 1e-10:
        return None
    longitude, latitude = max(west, min(east, longitude)), max(south, min(north, latitude))
    x = (longitude - west) / (east - west) * (grid['width'] - 1)
    y = (north - latitude) / (north - south) * (grid['height'] - 1)
    x0, y0 = int(x), int(y)
    x1, y1 = min(x0 + 1, grid['width'] - 1), min(y0 + 1, grid['height'] - 1)
    fx, fy = x - x0, y - y0
    values = [grid['values'][r * grid['width'] + c] for r, c in [(y0, x0), (y0, x1), (y1, x0), (y1, x1)]]
    if any(v is None or not math.isfinite(v) for v in values):
        return None
    return (values[0] * (1 - fx) + values[1] * fx) * (1 - fy) + (values[2] * (1 - fx) + values[3] * fx) * fy


def height_tile(dataset, z, x, y, size=33):
    count = 2 ** z
    if not 0 <= z <= 8 or not 0 <= x < count or not 0 <= y < count:
        raise ValueError('Tesela fuera de rango.')
    grid = grid_for(dataset)
    west, south, east, north = grid['bbox']
    dx, dy = (east - west) / count, (north - south) / count
    west, north = west + x * dx, north - y * dy
    values = [elevation(grid, west + dx * col / (size - 1), north - dy * row / (size - 1))
        for row in range(size) for col in range(size)]
    if any(value is None for value in values):
        raise ValueError('DEM sin cobertura completa en esta tesela; no se inventan elevaciones.')
    return {'width': size, 'height': size, 'heights': [round(v, 2) for v in values], 'vertical_datum': dataset.vertical_datum}
