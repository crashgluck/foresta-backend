import logging
import time
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.territorial.models import AnalysisJob
from apps.territorial.worker_db import worker_connection_scope, refresh_worker_connections

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Procesa análisis fuera de HTTP; ejecutar localmente o por cron con librerías GIS.'

    def add_arguments(self, parser):
        parser.add_argument('--max-jobs', type=int, default=1)
        parser.add_argument('--job')
        parser.add_argument('--recover-stale', action='store_true', help='Marca fallidos trabajos RUNNING detenidos hace más de dos horas.')

    def handle(self, *args, **options):
        with worker_connection_scope():
            self.process(options)

    def process(self, options):
        if options['recover_stale']:
            stale = AnalysisJob.objects.filter(status='RUNNING', started_at__lt=timezone.now() - timedelta(hours=2))
            if options['job']:
                stale = stale.filter(pk=options['job'])
            count = stale.update(
                status='FAILED', error='Worker interrumpido; vuelve a solicitar el análisis.', finished_at=timezone.now())
            self.stdout.write(f'Recuperados: {count}')
        qs = AnalysisJob.objects.filter(status='PENDING').order_by('created_at')
        if options['job']:
            qs = qs.filter(pk=options['job'])
        rows = list(qs[:max(1, min(options['max_jobs'], 20))])
        if not rows:
            self.stdout.write('No hay trabajos PENDING para ejecutar.')
            active = AnalysisJob.objects.filter(status='RUNNING').order_by('started_at')
            if options['job']:
                active = active.filter(pk=options['job'])
            for row in active[:5]:
                self.stdout.write(f'{row.pk} RUNNING desde {row.started_at}. Verifica si hay un worker activo antes de recuperar.')
            return
        for row in rows:
            refresh_worker_connections()
            # Atomic compare-and-set works on SQLite/MySQL/Postgres, without a new queue server.
            claimed = AnalysisJob.objects.filter(pk=row.pk, status='PENDING', cancel_requested=False).update(
                status='RUNNING', started_at=timezone.now(), progress=5)
            if not claimed:
                continue
            row.refresh_from_db()
            started = time.monotonic()
            try:
                from apps.territorial.processing import execute
                refresh_worker_connections()
                result = execute(row)
                refresh_worker_connections()
                row.refresh_from_db()
                if row.cancel_requested:
                    row.status = 'CANCELLED'; row.result = {}
                else:
                    row.status = 'COMPLETED'
                    row.result = {**result, 'elapsed_seconds': round(time.monotonic() - started, 3),
                        'dataset_checksum': row.dataset.checksum if row.dataset_id else None,
                        'algorithm_version': 'foresta-territorial-1'}
                    row.progress = 100
            except ImportError:
                row.status = 'FAILED'
                row.error = 'Worker sin dependencias GIS. Instala requirements-geospatial.txt en el entorno de procesamiento.'
            except ValueError as exc:
                row.status = 'FAILED'; row.error = str(exc)[:500]
            except Exception:
                logger.exception('Territorial worker failed for job %s', row.pk)
                row.status = 'FAILED'; row.error = 'Error de procesamiento. Revisa el registro del worker.'
            refresh_worker_connections()
            row.finished_at = timezone.now()
            row.save(update_fields=['status', 'result', 'error', 'progress', 'finished_at'])
            self.stdout.write(f'{row.pk} {row.status} {row.error}')
