"""Reuse the authoritative parcel polygons, without GIS dependencies."""
import math

from .conf import MAX_BBOX


def territory_bbox(buffer_deg=0):
    from .catalog import geometries
    from .worker_db import refresh_worker_connections
    refresh_worker_connections()
    points = [p for feature in geometries('parcels')
              for ring in feature['geometry']['coordinates'] for p in ring]
    if not points:
        raise ValueError('No hay perímetro disponible: importa la cartografía de parcelas existente.')
    if any(len(p) < 2 or not all(math.isfinite(v) for v in p[:2]) for p in points):
        raise ValueError('El perímetro contiene coordenadas inválidas.')
    box = [min(p[0] for p in points)-buffer_deg, min(p[1] for p in points)-buffer_deg,
           max(p[0] for p in points)+buffer_deg, max(p[1] for p in points)+buffer_deg]
    if not (MAX_BBOX[0] <= box[0] < box[2] <= MAX_BBOX[2] and MAX_BBOX[1] <= box[1] < box[3] <= MAX_BBOX[3]):
        raise ValueError('El perímetro excede el ámbito de Foresta; revisa la cartografía.')
    return box
