from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from apps.territorial.bundles import export_bundle, import_bundle, activate_dataset
from apps.territorial.models import Dataset


class Command(BaseCommand):
    help = 'Exporta/importa DEM portable sin reemplazar registros. Activación explícita.'

    def add_arguments(self, parser):
        parser.add_argument('action', choices=['export', 'import', 'activate'])
        parser.add_argument('--dataset')
        parser.add_argument('--file')

    def handle(self, *args, **options):
        try:
            action = options['action']
            if action == 'import':
                with Path(options['file']).open('rb') as handle:
                    row = import_bundle(handle)
                self.stdout.write(f'Importado {"DISPONIBLE" if row.active else "INACTIVO"}: {row.pk}')
            else:
                row = Dataset.objects.get(pk=options['dataset'], kind__in=['DEM', 'DSM', 'SATELLITE'])
                if action == 'activate':
                    activate_dataset(row)
                    self.stdout.write(f'Activo: {row.pk}')
                else:
                    # Exclusive creation prevents overwriting a previously prepared package.
                    with Path(options['file']).open('xb') as handle:
                        export_bundle(row, handle)
                    self.stdout.write(f'Exportado: {options["file"]}')
        except Exception as exc:
            raise CommandError(f'Operación no completada ({type(exc).__name__}): revisa archivo/dataset y permisos.') from None
