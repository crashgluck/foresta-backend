from django.core.management.base import BaseCommand
from apps.iot.models import Gate


class Command(BaseCommand):
    help = 'Registra los dos relés del firmware antiguo; no conecta MQTT ni acciona portones.'

    def handle(self, *args, **options):
        for channel in (1, 2):
            gate, created = Gate.objects.get_or_create(
                gateway_uid='GW-DEE775ABD84B', node_uid='codinterno2',
                component_uid=f'RELAY-PORTON-00{channel}',
                defaults={'name': f'Portón relé {channel}', 'pulse_ms': 700},
            )
            self.stdout.write(f'{gate.name}: {"creado" if created else "ya existe"}')
