import hashlib
import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from shapely.geometry import shape
from apps.territorial.models import Dataset
from apps.territorial.processing import save_json


class Command(BaseCommand):
    help = 'Importa polígonos de agua de Overpass JSON o GeoJSON para destinos hidrológicos explícitos.'

    def add_arguments(self, parser):
        parser.add_argument('--file', required=True)
        parser.add_argument('--source', default='')
        parser.add_argument('--name', default='')
        parser.add_argument('--license', default='')

    def handle(self, *args, **options):
        raw = Path(options['file']).read_bytes()
        data = json.loads(raw)
        features = []
        if data.get('type') == 'FeatureCollection':
            if not options['source']:
                raise CommandError('Declara --source para identificar la procedencia del GeoJSON.')
            features = data['features']
        else:
            for item in data.get('elements', []):
                points = [[p['lon'], p['lat']] for p in item.get('geometry', [])]
                if len(points) < 4 or points[0] != points[-1]:
                    continue
                features.append({'type': 'Feature', 'geometry': {'type': 'Polygon', 'coordinates': [points]},
                    'properties': {'name': item.get('tags', {}).get('name', f'Agua OSM {item["id"]}'), 'osm_id': item['id']}})
        if not features:
            raise CommandError('No hay polígonos de agua cerrados; no se inventan límites.')
        for feature in features:
            geom = shape(feature['geometry'])
            if geom.geom_type not in ['Polygon', 'MultiPolygon'] or not geom.is_valid:
                raise CommandError('Se requieren polígonos válidos en WGS84.')
        checksum = hashlib.sha256(raw).hexdigest()
        row, _ = Dataset.objects.get_or_create(checksum=checksum, defaults={
            'name': options['name'] or 'Agua cartografiada', 'kind': 'VECTOR',
            'source': options['source'] or 'OpenStreetMap contributors / Overpass · ODbL',
            'license': options['license'] or ('Consultar fuente declarada' if data.get('type') == 'FeatureCollection'
                else 'ODbL; cartografía comunitaria sin verificación de obra'),
            'metadata': {'semantic_type': 'waterbodies', 'osm_timestamp': data.get('osm3s', {}).get('timestamp_osm_base')}})
        row.artifact = save_json(f'datasets/{row.pk}/vector.json.gz', {'type': 'FeatureCollection', 'features': features})
        row.save(update_fields=['artifact'])
        self.stdout.write(f'{len(features)} polígonos de agua importados · {row.pk}')
