"""Portable, bounded DEM packages. Never extract paths supplied by an archive."""
import gzip
import hashlib
import io
import json
import math
import shutil
import zipfile

from django.db import transaction
from rest_framework import serializers

from .models import Dataset
from .serializers import DatasetSerializer, FiniteFloat
from .terrain import artifact_path, grid_for

MAX_PACKAGE = 100_000_000
MAX_GRID = 40_000_000
PRODUCTS = {'TRUE_COLOR', 'FALSE_COLOR', 'NDVI', 'NDMI', 'NBR'}
FILES = {'heightmap.json.gz', 'HILLSHADE.png'} | {p + '.png' for p in PRODUCTS}


class PackageMetadata(serializers.Serializer):
    name = serializers.CharField(max_length=180)
    kind = serializers.ChoiceField(choices=['DEM', 'DSM', 'SATELLITE'])
    source = serializers.CharField(max_length=180)
    source_url = serializers.URLField(max_length=1000, allow_blank=True, default='')
    acquired_at = serializers.DateTimeField(allow_null=True, default=None)
    resolution_m = FiniteFloat(min_value=.05, max_value=250)
    vertical_datum = serializers.CharField(max_length=100, allow_blank=True)
    license = serializers.CharField(max_length=250, allow_blank=True)
    checksum = serializers.RegexField(r'^[a-f0-9]{64}$')
    metadata = serializers.JSONField()
    crs = serializers.ChoiceField(choices=['EPSG:4326'])


def validate_grid(grid):
    from .conf import MAX_BBOX
    try:
        w, h, box, values = (grid[k] for k in ('width', 'height', 'bbox', 'values'))
        if type(w) is not int or type(h) is not int or min(w, h) < 2 or w*h > 2_000_000:
            raise ValueError()
        if len(box) != 4 or not all(type(v) in (int, float) and math.isfinite(v) for v in box):
            raise ValueError()
        if not (MAX_BBOX[0] <= box[0] < box[2] <= MAX_BBOX[2] and MAX_BBOX[1] <= box[1] < box[3] <= MAX_BBOX[3]):
            raise ValueError()
        if len(values) != w*h or not all(type(v) in (int, float) and math.isfinite(v) and -500 <= v <= 9000 for v in values):
            raise ValueError()
    except (KeyError, TypeError, ValueError):
        raise ValueError('Grilla inválida: revisa dimensiones, cobertura, NoData y alturas en metros.') from None
    return grid


def export_bundle(dataset, output):
    if dataset.kind == 'SATELLITE':
        payloads = {p + '.png': artifact_path(f'datasets/{dataset.pk}/{p}.png').read_bytes() for p in PRODUCTS}
    else:
        if dataset.kind not in ('DEM', 'DSM'):
            raise ValueError('Solo DEM/DSM o imágenes satelitales procesadas.')
        validate_grid(grid_for(dataset))
        payloads = {'heightmap.json.gz': artifact_path(dataset.artifact).read_bytes()}
        shade = artifact_path(f'datasets/{dataset.pk}/HILLSHADE.png')
        if shade.is_file():
            payloads['HILLSHADE.png'] = shade.read_bytes()
    manifest = {'format': 'foresta-terrain', 'version': 1, 'dataset': dict(DatasetSerializer(dataset).data),
                'files': {name: hashlib.sha256(data).hexdigest() for name, data in payloads.items()}}
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False))
        for name, data in payloads.items():
            archive.writestr(name, data)


def import_bundle(upload):
    try:
        with zipfile.ZipFile(upload) as archive:
            infos = archive.infolist()
            if any(info.flag_bits & 1 or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) for info in infos):
                raise ValueError('ZIP cifrado o compresión no compatible.')
            names = [info.filename for info in infos]
            if len(names) != len(set(names)) or not set(names) <= FILES | {'manifest.json'}:
                raise ValueError('Contenido no permitido en el paquete.')
            if sum(info.file_size for info in infos) > MAX_PACKAGE:
                raise ValueError('Paquete descomprimido demasiado grande.')
            if archive.getinfo('manifest.json').file_size > 64_000:
                raise ValueError('Manifiesto demasiado grande.')
            manifest = json.loads(archive.read('manifest.json'))
            if not isinstance(manifest, dict) or manifest.get('format') != 'foresta-terrain' or manifest.get('version') != 1:
                raise ValueError('Formato de paquete no compatible.')
            hashes = manifest['files']
            if not isinstance(hashes, dict) or set(hashes) != set(names)-{'manifest.json'}:
                raise ValueError('Inventario de archivos incompleto.')
            payloads = {name: archive.read(name) for name in hashes}
            if any(hashlib.sha256(data).hexdigest() != hashes[name] for name, data in payloads.items()):
                raise ValueError('Checksum incorrecto; vuelve a transferir el paquete.')
        meta = PackageMetadata(data=manifest['dataset'])
        meta.is_valid(raise_exception=True)
        attrs = meta.validated_data
        if not isinstance(attrs['metadata'], dict):
            raise ValueError('Metadatos inválidos.')
        if attrs['kind'] == 'SATELLITE':
            if set(payloads) != {p + '.png' for p in PRODUCTS}:
                raise ValueError('Se requieren los cinco productos satelitales procesados.')
            grid = validate_grid({'width': 2, 'height': 2, 'bbox': manifest['dataset']['bbox'], 'values': [0]*4})
            dimensions = (attrs['metadata']['width'], attrs['metadata']['height'])
            if any(type(v) is not int or v < 2 for v in dimensions) or math.prod(dimensions) > 2_000_000:
                raise ValueError('Dimensiones de imagen no admitidas.')
        else:
            if not set(payloads) <= {'heightmap.json.gz', 'HILLSHADE.png'} or 'heightmap.json.gz' not in payloads:
                raise ValueError('Archivos de terreno incompletos.')
            with gzip.GzipFile(fileobj=io.BytesIO(payloads['heightmap.json.gz'])) as stream:
                raw = stream.read(MAX_GRID+1)
            if len(raw) > MAX_GRID:
                raise ValueError('Grilla descomprimida demasiado grande.')
            grid = validate_grid(json.loads(raw))
            content_hash = hashlib.sha256(json.dumps(grid, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            attrs['metadata'].update(width=grid['width'], height=grid['height'], min_elevation_m=min(grid['values']),
                                     max_elevation_m=max(grid['values']), portable_content_sha256=content_hash,
                                     units='m', height_reference='sample-centers')
            dimensions = (grid['width'], grid['height'])
        for name in (name for name in payloads if name.endswith('.png')):
            from PIL import Image
            try:
                with Image.open(io.BytesIO(payloads[name])) as image:
                    if image.format != 'PNG' or image.size != dimensions:
                        raise ValueError('Imagen incompatible con los metadatos.')
                    image.verify()
            except Image.DecompressionBombError:
                raise ValueError('Imagen excede las dimensiones permitidas.') from None
    except (zipfile.BadZipFile, KeyError, TypeError, OSError, EOFError, UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError('Paquete territorial corrupto o incompleto.') from None
    # Always allocate new UUIDs; never overwrite existing data, users or job histories.
    row = Dataset(**attrs, bbox=grid['bbox'], active=attrs['kind'] == 'SATELLITE')
    directory = artifact_path(f'datasets/{row.pk}')
    directory.mkdir(parents=True, exist_ok=False)
    try:
        for name, data in payloads.items():
            (directory / name).write_bytes(data)
        row.artifact = f'datasets/{row.pk}/heightmap.json.gz' if row.kind != 'SATELLITE' else ''
        with transaction.atomic():
            row.save(force_insert=True)
    except Exception:
        shutil.rmtree(directory)
        raise
    return row


def activate_dataset(row):
    from .models import TerrainActivation
    if row.kind not in ('DEM', 'DSM'):
        raise ValueError('Solo se activan modelos de elevación.')
    validate_grid(grid_for(row))
    with transaction.atomic():
        # The singleton is created by migration; serializes concurrent activations on MySQL.
        TerrainActivation.objects.select_for_update().get(pk=1)
        Dataset.objects.filter(kind__in=['DEM', 'DSM'], active=True).exclude(pk=row.pk).update(active=False)
        Dataset.objects.filter(pk=row.pk).update(active=True)
    row.refresh_from_db()
    return row
