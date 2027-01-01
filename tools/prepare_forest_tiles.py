"""Offline vegetation LOD derived from the unchanged, already draped scene."""
import gzip
import hashlib
import json
from collections import defaultdict
from pathlib import Path


def write_resource(root, kind, data):
    raw = json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
    name = f'{kind}-{hashlib.sha256(raw).hexdigest()[:12]}.json.gz'
    compressed = gzip.compress(raw, mtime=0)
    target = root / name
    if not target.exists():
        pending = target.with_suffix('.pending')
        pending.write_bytes(compressed)
        pending.replace(target)
    return {'file': name, 'bytes': len(target.read_bytes()), 'sha256': hashlib.sha256(target.read_bytes()).hexdigest()}


def prepare(root, manifest):
    def read(record):
        return json.loads(gzip.decompress((root / record['file']).read_bytes()))

    grid = read(manifest['terrain'])
    layer = next(item for item in manifest['layers'] if item['id'] == 'vegetation')
    features = read(layer)['features']
    cells = grid['width'] - 1
    step = grid['step']
    stride = max(1, (cells + 3) // 4)
    tiles = defaultdict(lambda: defaultdict(list))
    mask = [0] * (cells * cells)
    strengths = {'Bosque': 3, 'Matorral': 2}
    for feature in features:
        positions = feature.pop('surface_positions')
        strength = strengths.get(feature['properties']['vegetation_type'], 1)
        for start in range(0, len(positions), 9):
            tri = positions[start:start + 9]
            # Triangles were clipped against the DEM, so each belongs to one cell.
            col, row = [max(0, min(cells - 1, int((sum(tri[i::3]) / 3 - origin) / step)))
                        for i, origin in [(0, grid['west']), (2, grid['north'])]]
            tiles[col // stride, row // stride][feature['id']].extend(tri)
            mask[row * cells + col] = max(mask[row * cells + col], strength)

    lod = write_resource(root, 'cover', {'mask': mask})
    lod['tiles'] = []
    for (col, row), groups in sorted(tiles.items()):
        parts = [dict(id=f['id'], properties=f['properties'], surface_positions=groups[f['id']])
                 for f in features if f['id'] in groups]
        x, z = grid['west'] + col * stride * step, grid['north'] + row * stride * step
        ys = [y for values in groups.values() for y in values[1::3]]
        bounds = [x, min(ys), z, x + stride * step, max(ys) + 6, z + stride * step]
        lod['tiles'].append(dict(bounds=bounds, **write_resource(root, 'sector', {'features': parts})))
    manifest['cover'] = lod


if __name__ == '__main__':
    folder = Path(__file__).resolve().parents[1] / 'apps/territorial/data/interactive'
    path = folder / 'manifest.json'
    scene = json.loads(path.read_bytes())
    prepare(folder, scene)
    temp = path.with_suffix('.pending')
    temp.write_text(json.dumps(scene, ensure_ascii=False, separators=(',', ':')), encoding='utf8')
    temp.replace(path)
    print(len(scene['cover']['tiles']), 'sectors, preview bytes:', scene['cover']['bytes'])
