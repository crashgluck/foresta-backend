import os
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.core.management import call_command, CommandError
from django.db import OperationalError
from django.test import SimpleTestCase

from config.runtime import configure_native_threads, THREAD_VARIABLES


class NativeThreadTests(SimpleTestCase):
    def test_defaults_are_single_thread_and_explicit_environment_is_preserved(self):
        with patch.dict(os.environ, {}, clear=True):
            configure_native_threads()
            self.assertTrue(all(os.environ[key]=='1' for key in THREAD_VARIABLES))
        with patch.dict(os.environ, {'OPENBLAS_NUM_THREADS':'2'}, clear=True):
            configure_native_threads()
            self.assertEqual(os.environ['OPENBLAS_NUM_THREADS'],'2')
            self.assertEqual(os.environ['OMP_NUM_THREADS'],'1')

    def test_direct_dem_import_uses_worker_connection_scope(self):
        from .worker_db import refresh_worker_connections
        conn=SimpleNamespace(in_atomic_block=False,connection=object(),get_autocommit=lambda:True)
        conn.close=Mock()
        def fail(options):
            refresh_worker_connections()
            raise CommandError('test only')
        with patch('apps.territorial.worker_db.connections.all',return_value=[conn]), \
                patch('apps.territorial.management.commands.import_territorial_dem.Command.import_dem',side_effect=fail):
            with self.assertRaises(CommandError):call_command('import_territorial_dem',skip_checks=True)
        self.assertEqual(conn.close.call_count,3)

    def test_direct_dem_database_failure_reports_database_not_raster_or_secret(self):
        with patch('apps.territorial.extent.territory_bbox',side_effect=OperationalError(4031,'private details')):
            with self.assertRaisesMessage(CommandError,'La base de datos no está disponible') as error:
                call_command('import_territorial_dem',skip_checks=True)
        self.assertNotIn('private details',str(error.exception))
