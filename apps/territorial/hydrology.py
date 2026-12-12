"""Deterministic priority-flood + D8, exclusively on a projected metric grid.

Flats follow non-ascending priority-flood parents; preserved pits remain terminal.
No discharge or flood depth is inferred from rainfall totals.
"""
import heapq
import math
from collections import deque

import numpy as np

NEIGHBORS = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)]


def condition_dem(dem, sinks=None):
    dem = np.asarray(dem, dtype=float)
    if dem.ndim != 2 or min(dem.shape) < 3 or not np.isfinite(dem).all():
        raise ValueError('El DEM debe ser una matriz finita de al menos 3 × 3, sin NoData.')
    height, width = dem.shape
    filled = dem.copy()
    seen = np.zeros(dem.shape, bool)
    parent = np.full(dem.size, -1, dtype=np.int64)
    rank = np.zeros(dem.size, dtype=np.int64)
    heap = []
    for row in range(height):
        for col in range(width):
            if row in [0, height - 1] or col in [0, width - 1] or (sinks is not None and sinks[row, col]):
                idx = row * width + col
                heapq.heappush(heap, (float(dem[row, col]), idx))
                seen[row, col] = True
    order = 0
    while heap:
        level, idx = heapq.heappop(heap)
        rank[idx] = order
        order += 1
        row, col = divmod(idx, width)
        for dr, dc in NEIGHBORS:
            nr, nc = row + dr, col + dc
            if 0 <= nr < height and 0 <= nc < width and not seen[nr, nc]:
                seen[nr, nc] = True
                filled[nr, nc] = max(level, dem[nr, nc])
                parent[nr * width + nc] = idx
                heapq.heappush(heap, (float(filled[nr, nc]), nr * width + nc))
    return filled, parent, rank


def d8(dem, dx, dy=None, *, sinks=None, preserve_depressions=False):
    dy = dy or dx
    if dx <= 0 or dy <= 0:
        raise ValueError('Tamaño de celda métrico positivo requerido.')
    filled, parent, rank = condition_dem(dem, sinks)
    routing = np.asarray(dem, dtype=float) if preserve_depressions else filled
    height, width = filled.shape
    downstream = np.full(filled.size, -1, dtype=np.int64)
    directions = np.zeros(filled.size, dtype=np.uint8)
    for row in range(1, height - 1):
        for col in range(1, width - 1):
            idx = row * width + col
            if sinks is not None and sinks[row, col]:
                continue
            best_slope, target, code = 0, -1, 0
            for n, (dr, dc) in enumerate(NEIGHBORS):
                slope = (routing[row, col] - routing[row + dr, col + dc]) / math.hypot(dc * dx, dr * dy)
                if slope > best_slope:
                    best_slope, target, code = slope, (row + dr) * width + col + dc, n + 1
            if target < 0:
                target = int(parent[idx])
                if target >= 0 and routing.ravel()[target] > routing[row, col]:
                    target = -1
                if target >= 0:
                    tr, tc = divmod(target, width)
                    code = NEIGHBORS.index((tr - row, tc - col)) + 1
            downstream[idx], directions[idx] = target, code
    indegree = np.bincount(downstream[downstream >= 0], minlength=filled.size)
    queue = deque(np.flatnonzero(indegree == 0).tolist())
    accumulation = np.ones(filled.size, dtype=np.int64)
    order = []
    while queue:
        idx = queue.popleft()
        order.append(idx)
        target = downstream[idx]
        if target >= 0:
            accumulation[target] += accumulation[idx]
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(int(target))
    if len(order) != filled.size:
        raise ValueError('Ciclo detectado en dirección de flujo.')
    basin = np.full(filled.size, -1, dtype=np.int64)
    for idx in reversed(order):
        target = downstream[idx]
        basin[idx] = idx if target < 0 else basin[target]
    dz_south, dz_east = np.gradient(np.asarray(dem, dtype=float), dy, dx)
    slope = np.degrees(np.arctan(np.hypot(dz_east, dz_south)))
    aspect = np.mod(np.degrees(np.arctan2(-dz_east, dz_south)), 360)
    aspect[slope < 1e-8] = np.nan
    return {'filled': filled, 'fill_depth_m': filled - dem, 'downstream': downstream,
        'direction': directions.reshape(filled.shape), 'accumulation': accumulation.reshape(filled.shape),
        'basin': basin.reshape(filled.shape), 'slope_deg': slope, 'aspect_deg': aspect,
        'cell_area_m2': dx * dy, 'outlet_total_cells': int(accumulation[downstream < 0].sum())}


def potential_volume(accumulated_cells, cell_area_m2, rainfall_mm, runoff_coefficient):
    if not 0 <= rainfall_mm <= 1000 or not 0 <= runoff_coefficient <= 1:
        raise ValueError('Precipitación 0–1000 mm y coeficiente 0–1 requeridos.')
    return accumulated_cells * cell_area_m2 * rainfall_mm / 1000 * runoff_coefficient


def viewshed(dem, observer, dx, *, height_m=10, target_height_m=0, radius_m=2000,
        heading_deg=0, fov_deg=360, refraction=0.13):
    """Sample every crossed raster cell; curvature/refraction correction, terrain-only."""
    rows, cols = dem.shape
    r0, c0 = observer
    if not (0 <= r0 < rows and 0 <= c0 < cols):
        raise ValueError('Observador fuera del DEM.')
    result = np.full(dem.shape, 255, dtype=np.uint8)  # 255: outside tested area
    eye = float(dem[r0, c0]) + height_m
    radius_cells = math.ceil(radius_m / dx)
    for row in range(max(0, r0 - radius_cells), min(rows, r0 + radius_cells + 1)):
        for col in range(max(0, c0 - radius_cells), min(cols, c0 + radius_cells + 1)):
            dr, dc = row - r0, col - c0
            distance = math.hypot(dr, dc) * dx
            bearing = math.degrees(math.atan2(dc, -dr)) % 360
            if distance > radius_m or abs((bearing - heading_deg + 180) % 360 - 180) > fov_deg / 2:
                continue
            if distance == 0:
                result[row, col] = 1
                continue
            correction = (1 - refraction) * distance ** 2 / (2 * 6371008.8)
            target_slope = (float(dem[row, col]) + target_height_m - correction - eye) / distance
            steps = max(abs(dr), abs(dc)) * 2
            visible = True
            visited = set()
            for step in range(1, steps):
                t = step / steps
                rr, cc = round(r0 + dr * t), round(c0 + dc * t)
                if (rr, cc) in visited or (rr, cc) in [(r0, c0), (row, col)]:
                    continue
                visited.add((rr, cc))
                dd = math.hypot(rr - r0, cc - c0) * dx
                terrain = float(dem[rr, cc]) - (1 - refraction) * dd ** 2 / (2 * 6371008.8)
                if (terrain - eye) / dd > target_slope + 1e-10:
                    visible = False
                    break
            result[row, col] = int(visible)
    return result


def normalized_difference(a, b, valid=None):
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    mask = np.isfinite(a) & np.isfinite(b) & (np.abs(a + b) > 1e-10)
    if valid is not None:
        mask &= valid
    result = np.full(a.shape, np.nan)
    np.divide(a - b, a + b, out=result, where=mask)
    return result
