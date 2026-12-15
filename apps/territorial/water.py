"""Explicit mapped water polygons; a missing polygon never becomes an invented lake."""
import gzip
import hashlib
import json

from .models import Dataset
from .terrain import artifact_path


def water_signature():
    rows = [(str(row.pk), row.checksum) for row in Dataset.objects.filter(kind='VECTOR', active=True)
        if row.metadata.get('semantic_type') == 'waterbodies']
    return hashlib.sha256(json.dumps(sorted(rows)).encode()).hexdigest()


def water_features():
    from .worker_db import refresh_worker_connections
    refresh_worker_connections()
    output = []
    for row in Dataset.objects.filter(kind='VECTOR', active=True):
        if row.metadata.get('semantic_type') != 'waterbodies':
            continue
        with gzip.open(artifact_path(row.artifact), 'rt', encoding='utf-8') as handle:
            data = json.load(handle)
        for item in data['features']:
            output.append({**item, 'properties': {**item.get('properties', {}), 'source': row.source,
                'dataset_id': str(row.pk), 'verified_in_field': False}})
    return output


def water_mask(features, shape, transform):
    import numpy as np
    from pyproj import Transformer
    from shapely.geometry import shape as geometry_shape, mapping
    from shapely.ops import transform as project_geometry
    from rasterio.features import rasterize
    if not features:
        return np.zeros(shape, dtype='int32')
    project = Transformer.from_crs('EPSG:4326', 'EPSG:32719', always_xy=True).transform
    shapes = [(mapping(project_geometry(project, geometry_shape(f['geometry']))), index + 1)
        for index, f in enumerate(features)]
    return rasterize(shapes, out_shape=shape, transform=transform, fill=0, dtype='int32', all_touched=False)
