import math
import os
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError

from apps.territorial.conf import DEFAULT_BBOX, data_root, option
from apps.territorial.worker_db import worker_connection_scope, refresh_worker_connections


class Command(BaseCommand):
    help = 'Importa DEM/DSM real desde GeoTIFF local, Copernicus COG público u OpenTopography.'

    def add_arguments(self, parser):
        parser.add_argument('--file')
        parser.add_argument('--cache-source', action='store_true', help='Guarda una vez la tesela pública completa; útil si el proxy limita lecturas COG.')
        parser.add_argument('--provider', choices=['copernicus', 'opentopography'], default='copernicus')
        parser.add_argument('--demtype', choices=['COP30', 'COP90', 'SRTMGL1', 'NASADEM', 'AW3D30', 'ANADEM'], default='COP30')
        parser.add_argument('--name', default='Foresta y cuencas circundantes · Copernicus GLO-30')
        parser.add_argument('--bbox', nargs=4, type=float, metavar=('WEST', 'SOUTH', 'EAST', 'NORTH'))
        parser.add_argument('--buffer-deg', type=float, default=.07)
        parser.add_argument('--resolution', type=float, default=30)
        parser.add_argument('--vertical-datum', help='Datum vertical real del producto; nunca inferido para archivos locales.')
        parser.add_argument('--acquired-at', help='Fecha ISO real del levantamiento; no fecha de descarga.')

    def handle(self, *args, **options):
        with worker_connection_scope():
            return self.import_dem(options)

    def import_dem(self, options):
        try:
            from apps.territorial.processing import ingest_raster
            from apps.territorial.extent import territory_bbox
            bbox = options['bbox'] or territory_bbox(options['buffer_deg'])
            if not all(math.isfinite(v) for v in bbox) or not bbox[0] < bbox[2] or not bbox[1] < bbox[3]:
                raise CommandError('BBox inválido.')
            source_url, license_label = '', 'Licencia del levantamiento: confirmar con su titular'
            if options['file']:
                path = Path(options['file']).resolve()
                if not path.is_file() or path.suffix.lower() not in ['.tif', '.tiff']:
                    raise CommandError('Indica un GeoTIFF local existente.')
                source = 'Levantamiento local'
            elif options['provider'] == 'opentopography':
                api_key = option('OPENTOPOGRAPHY_API_KEY')
                if not api_key:
                    raise CommandError('Falta OPENTOPOGRAPHY_API_KEY; revisa la licencia/cuota de tu cuenta. Alternativa: --provider copernicus.')
                # Credentials are never persisted or printed.
                query = {'demtype': options['demtype'], 'west': bbox[0], 'south': bbox[1], 'east': bbox[2], 'north': bbox[3],
                    'outputFormat': 'GTiff', 'API_Key': api_key}
                path = data_root() / 'sources' / str(uuid.uuid4()) / f'opentopography-{options["demtype"]}-foresta.tif'
                self.download('https://portal.opentopography.org/API/globaldem?' + urlencode(query), path)
                source = 'OpenTopography ' + options['demtype']
                source_url = 'https://portal.opentopography.org/apidocs/'
                license_label = 'Licencia dataset y términos OpenTopography: confirmar según producto/cuenta'
            else:
                lon, lat = math.floor(bbox[0]), math.floor(bbox[1])
                if math.floor(bbox[2]) != lon or math.floor(bbox[3]) != lat:
                    raise CommandError('El recorte cruza teselas de 1°. Mosaícalas en QGIS e importa --file.')
                code = f'Copernicus_DSM_COG_10_{"N" if lat >= 0 else "S"}{abs(lat):02d}_00_{"E" if lon >= 0 else "W"}{abs(lon):03d}_00_DEM'
                source_url = f'https://copernicus-dem-30m.s3.amazonaws.com/{code}/{code}.tif'
                # COG window reads issue HTTP ranges; no repeated whole-raster downloads.
                path = source_url
                if options['cache_source']:
                    path = data_root() / 'sources' / f'{code}.tif'
                    self.download_ranges(source_url, path)
                source = 'Copernicus DEM GLO-30 · 2021 release'
                license_label = 'Copernicus DEM GLO-30 Free & Open; DLR e.V. 2010–2014 / Airbus Defence and Space GmbH 2014–2018'
            datum = options['vertical_datum']
            if not datum:
                datum = 'Sin especificar' if options['file'] else ('EGM2008 orthometric' if options['provider'] == 'copernicus' or options['demtype'] in ['COP30', 'COP90']
                    else 'EGM96 orthometric' if options['demtype'] in ['SRTMGL1', 'NASADEM', 'AW3D30'] else 'Sin especificar')
            row = ingest_raster(str(path), name=options['name'], source=source, source_url=source_url,
                bbox=bbox, resolution_m=options['resolution'], vertical_datum=datum,
                license_label=license_label,
                acquired_at=datetime.fromisoformat(options['acquired_at'].replace('Z', '+00:00')) if options['acquired_at'] else None)
            if isinstance(path, Path) and path.is_relative_to(data_root()):
                row.metadata['original_artifact'] = path.relative_to(data_root()).as_posix()
                refresh_worker_connections()
                row.save(update_fields=['metadata'])
            self.stdout.write(self.style.SUCCESS(f'Dataset {row.pk}: {row.metadata["width"]} × {row.metadata["height"]}; '
                f'elevación {row.metadata["min_elevation_m"]}–{row.metadata["max_elevation_m"]} m; bbox {row.bbox}'))
        except ImportError as exc:
            raise CommandError('Instala requirements-geospatial.txt en el worker local.') from exc
        except CommandError:
            raise
        except OperationalError:
            raise CommandError('La base de datos no está disponible durante la importación. Revisa MySQL y vuelve a ejecutar cuando se restablezca la conexión.') from None
        except Exception as exc:
            # Upstream exception strings may contain an API key; do not print them.
            raise CommandError(f'No fue posible importar el DEM ({type(exc).__name__}). Revisa conectividad, cobertura, CRS y unidades.') from None

    def download(self, url, path):
        if path.exists():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix('.part')
        try:
            with urlopen(Request(url, headers={'User-Agent': 'Foresta-Territorial/1.0'}), timeout=120) as response, temp.open('wb') as handle:
                size = 0
                while chunk := response.read(1024 * 1024):
                    size += len(chunk)
                    if size > 150_000_000:
                        raise CommandError('Descarga superior a 150 MB; reduce el recorte.')
                    handle.write(chunk)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)

    def download_ranges(self, url, path):
        from concurrent.futures import ThreadPoolExecutor
        import time
        if path.exists():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with urlopen(Request(url, method='HEAD'), timeout=30) as response:
            size = int(response.headers['Content-Length'])
        if not 0 < size <= 150_000_000:
            raise CommandError('Tamaño de origen no permitido.')
        chunk_size = 512 * 1024
        count = math.ceil(size / chunk_size)
        def fetch(index):
            start, end = index * chunk_size, min(size - 1, (index + 1) * chunk_size - 1)
            target = path.with_suffix(f'.part{index}')
            if target.exists() and target.stat().st_size == end - start + 1:
                return target
            for attempt in range(3):
                try:
                    with urlopen(Request(url, headers={'Range': f'bytes={start}-{end}'}), timeout=90) as response:
                        if response.status != 206 or response.headers.get('Content-Range') != f'bytes {start}-{end}/{size}':
                            raise ValueError('Respuesta Range inconsistente.')
                        content = response.read(end - start + 2)
                    if len(content) != end - start + 1:
                        raise ValueError('Fragmento incompleto.')
                    target.write_bytes(content)
                    return target
                except Exception:
                    if attempt == 2:
                        raise
                    time.sleep(.5)
        workers = max(1, min(4, int(option('TERRITORIAL_DOWNLOAD_THREADS', '1'))))
        if workers == 1:
            parts = [fetch(index) for index in range(count)]
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                parts = list(pool.map(fetch, range(count)))
        temp = path.with_suffix('.part')
        with temp.open('wb') as output:
            for part in parts:
                output.write(part.read_bytes())
        if temp.stat().st_size != size:
            raise CommandError('Origen incompleto.')
        temp.replace(path)
        for part in parts:
            part.unlink(missing_ok=True)
        self.stdout.write(f'Origen público guardado: {size} bytes.')
