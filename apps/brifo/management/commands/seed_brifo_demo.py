"""A repeatable tutorial scenario, strictly separate from the real inventory."""
from uuid import UUID
from django.core.management.base import BaseCommand
from django.db import transaction
from apps.brifo.models import Incident, Element, Deployment, IncidentEvent
from apps.brifo.geometry import legacy_polygon
from apps.maps_app.models import ParcelMapGeometry

DEMO_ID = UUID('ef265dd5-c40e-4382-bfdd-70d0c881e001')
GUIDE = '''PRÁCTICA: humo ficticio y coordinación en 2 minutos.
1. Pulsa «Ubicar foco» solo si quieres cambiar su ubicación ficticia. Aplica y guarda.
2. En la barra inferior pulsa Reproducir para avanzar por las ocho etapas. Si aparece DEMO-VUELO, márcalo para animar también un vuelo ilustrativo. Sin cartografía disponible no se crea un recorrido ni se inventan coordenadas.
3. Usa Pausar, Reiniciar, +30 s o ×5. El nombre de la etapa cambia al avanzar.
4. Las etapas son un guion: no cambian automáticamente estados ni registran avisos reales.
5. En Recursos movilizados prueba Registrar llegada y Liberar recurso. Solo afecta a los recursos DEMO.
6. En Evento / novedad escribe «EJERCICIO: aviso simulado a Bomberos» y pulsa Registrar evento. No se envía ningún aviso real.
7. Prueba Suspender primera intervención y escribe «EJERCICIO: fin de la práctica». Verás el registro en la bitácora.
8. Recarga la página, vuelve a Simulación y abre este escenario: los datos guardados siguen allí.
El foco y el vuelo son ilustrativos, basados en coordenadas cartográficas existentes. No son un incendio, una ruta terrestre habilitada ni instrucciones de combate.'''


class Command(BaseCommand):
    help = 'Crea un escenario didáctico persistente; no modifica recursos reales.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true')

    @transaction.atomic
    def handle(self, *args, **options):
        ring = None
        for raw in ParcelMapGeometry.objects.exclude(coordinates=None).values_list('coordinates', flat=True):
            ring = legacy_polygon(raw)
            if ring:
                break
        point = {'type': 'Point', 'coordinates': ring[0]} if ring else None
        stages = [{'name': name, 'seconds': 15} for name in [
            '1 · Detección ficticia', '2 · Alerta de ejercicio', '3 · Movilización simulada',
            '4 · Revisión ilustrativa de accesos', '5 · Observación de práctica',
            '6 · Llegada ficticia de Bomberos', '7 · Traspaso simulado', '8 · Vigilancia y cierre de práctica']]
        incident, created = Incident.all_objects.get_or_create(code=DEMO_ID, defaults={
            'name': 'DEMO · Mi primera práctica BRIFO (2 minutos)', 'simulation': True,
            'geometry': point, 'fire_type': 'Humo ficticio · ejercicio de uso', 'stages': stages, 'notes': GUIDE})
        if not incident.simulation or incident.is_deleted:
            self.stdout.write('El escenario existe y fue retirado o modificado; no se sobrescribe.')
            return
        for code, name, resource_type in [('DEMO-D1', 'Dron ficticio de práctica', 'Vigilancia aérea'), ('DEMO-A1', 'Aljibe ficticio de práctica', 'Aljibe móvil')]:
            resource, _ = Element.all_objects.get_or_create(code=code, defaults={
                'name': name, 'kind': 'RESOURCE', 'incident': incident, 'validation': 'PROPOSED',
                'geometry': point, 'status': 'Movilizado', 'properties': {'resource_type': resource_type},
                'description': 'SIMULACIÓN DIDÁCTICA: no representa un recurso real ni ubicación verificada.'})
            if resource.incident_id == incident.pk and not resource.is_deleted:
                Deployment.objects.get_or_create(incident=incident, resource=resource, defaults={'notes': 'SIMULACIÓN: asignación de práctica.'})
        if ring:
            drone = Element.objects.filter(code='DEMO-D1', incident=incident).first()
            Element.all_objects.get_or_create(code='DEMO-VUELO', defaults={
                'name': 'Vuelo ilustrativo para aprender a usar el reproductor', 'kind': 'ROUTE',
                'incident': incident, 'resource': drone, 'validation': 'PROPOSED',
                'geometry': {'type': 'LineString', 'coordinates': ring},
                'properties': {'route_type': 'Ronda de dron', 'speed_kmh': 20},
                'description': 'Recorrido aéreo ficticio sobre una referencia cartográfica existente. No es ruta terrestre ni plan de vuelo aprobado.'})
        if created:
            IncidentEvent.objects.create(incident=incident, text='EJERCICIO: escenario didáctico creado. No existe una emergencia real.')
        if options['dry_run']:
            transaction.set_rollback(True)
        self.stdout.write(f'DEMO BRIFO: {"creado" if created else "ya existente, sin reiniciar cambios"}. Vuelo: {"disponible" if ring else "pendiente de cartografía; las etapas sí se pueden reproducir"}. Dry-run: {options["dry_run"]}.')
