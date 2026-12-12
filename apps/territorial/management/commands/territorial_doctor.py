import importlib
import json
import platform
from django.core.management.base import BaseCommand, CommandError
from apps.territorial.administration import diagnostics


class Command(BaseCommand):
    help = 'Comprueba almacenamiento territorial y, opcionalmente, dependencias nativas del worker.'

    def add_arguments(self, parser):
        parser.add_argument('--gis', action='store_true')

    def handle(self, *args, **options):
        report = diagnostics()
        report.update(python=platform.python_version(), system=platform.system())
        failed = not report['storage_writable'] or not report['absolute_storage']
        if options['gis']:
            report['native_imports'] = {}
            for module in report['dependencies_detected']:
                try:
                    imported = importlib.import_module(module)
                    report['native_imports'][module] = getattr(imported, '__version__', 'OK')
                except Exception:
                    report['native_imports'][module] = 'FAILED'
                    failed = True
        self.stdout.write(json.dumps(report, indent=2, ensure_ascii=False))
        if failed:
            raise CommandError('Diagnóstico no satisfactorio; revisa almacenamiento/dependencias.')
