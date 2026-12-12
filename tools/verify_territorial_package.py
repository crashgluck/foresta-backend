"""Cross-platform, standard-library package check (also runs on Linux without Django/GIS)."""
import gzip
import hashlib
import json
import platform
import sys
import zipfile

with zipfile.ZipFile(sys.argv[1]) as archive:
    manifest = json.loads(archive.read('manifest.json'))
    for name, checksum in manifest['files'].items():
        assert hashlib.sha256(archive.read(name)).hexdigest() == checksum, name
    grid = json.loads(gzip.decompress(archive.read('heightmap.json.gz')))
    assert len(grid['values']) == grid['width'] * grid['height']
    assert manifest['dataset']['checksum'] == '07a0a64c21f738e266a73e9e7a1709a5a3fe1979b4b71f8b698412be67323089'
    print(json.dumps({'pass': True, 'system': platform.system(), 'python': platform.python_version(),
        'width': grid['width'], 'height': grid['height'], 'minimum': min(grid['values']),
        'maximum': max(grid['values']), 'files': list(manifest['files'])}, indent=2))
