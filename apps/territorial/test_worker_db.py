from unittest.mock import Mock, patch

from django.core.management import call_command
from django.db import connection, OperationalError
from django.test import SimpleTestCase, TransactionTestCase

from apps.accounts.models import User
from .models import AnalysisJob
from .worker_db import refresh_worker_connections, worker_connection_scope


class WorkerConnectionTests(SimpleTestCase):
    def test_only_worker_scope_closes_connections_and_never_atomic_connections(self):
        idle = Mock(in_atomic_block=False, connection=object())
        atomic = Mock(in_atomic_block=True, connection=object())
        manual = Mock(in_atomic_block=False, connection=object())
        manual.get_autocommit.return_value = False
        with patch('apps.territorial.worker_db.connections.all', return_value=[idle, atomic, manual]):
            refresh_worker_connections()
            idle.close.assert_not_called()
            with worker_connection_scope():
                refresh_worker_connections()
            self.assertEqual(idle.close.call_count, 3)
            atomic.close.assert_not_called()
            manual.close.assert_not_called()
            refresh_worker_connections()
            self.assertEqual(idle.close.call_count, 3)

    def test_scope_is_cleared_after_exception(self):
        idle = Mock(in_atomic_block=False, connection=object())
        with patch('apps.territorial.worker_db.connections.all', return_value=[idle]):
            with self.assertRaises(ValueError):
                with worker_connection_scope():
                    raise ValueError('test')
            idle.close.reset_mock()
            refresh_worker_connections()
            idle.close.assert_not_called()


class WorkerLifecycleTests(TransactionTestCase):
    def test_no_pending_jobs_reports_running_state_without_reexecuting(self):
        from io import StringIO
        from django.utils import timezone
        user=User.objects.create_user(email='idle-worker-test@example.invalid',password='test-only',role='OPERADOR')
        job=AnalysisJob.objects.create(kind='SATELLITE',created_by=user,status='RUNNING',started_at=timezone.now())
        output=StringIO()
        with patch('apps.territorial.processing.execute') as execute:
            call_command('process_territorial_jobs',stdout=output)
        execute.assert_not_called()
        job.refresh_from_db()
        self.assertEqual(job.status,'RUNNING')
        self.assertIn('No hay trabajos PENDING',output.getvalue())
        self.assertIn(str(job.pk),output.getvalue())

    def test_lost_connection_records_failure_and_next_job_runs_without_reexecuting_work(self):
        user = User.objects.create_user(email='worker-test@example.invalid',password='test-only',role='OPERADOR')
        first = AnalysisJob.objects.create(kind='SATELLITE',created_by=user)
        second = AnalysisJob.objects.create(kind='SATELLITE',created_by=user)
        with patch('apps.territorial.processing.execute',side_effect=[OperationalError(4031,'idle timeout'),{'ok':True}]) as execute, \
                patch.object(connection,'close',wraps=connection.close) as close:
            call_command('process_territorial_jobs',max_jobs=2,verbosity=0)
            self.assertGreaterEqual(close.call_count, 6)
        first.refresh_from_db(); second.refresh_from_db()
        self.assertEqual(first.status,'FAILED')
        self.assertEqual(second.status,'COMPLETED')
        self.assertEqual(execute.call_count,2)
        self.assertIsNotNone(first.finished_at)

    def test_targeted_stale_recovery_does_not_change_other_jobs(self):
        from datetime import timedelta
        from django.utils import timezone
        user=User.objects.create_user(email='recovery-test@example.invalid',password='test-only',role='OPERADOR')
        jobs=[AnalysisJob.objects.create(kind='SATELLITE',created_by=user,status='RUNNING',
            started_at=timezone.now()-timedelta(hours=3)) for _ in range(2)]
        call_command('process_territorial_jobs',recover_stale=True,job=str(jobs[0].pk),verbosity=0)
        for job in jobs:job.refresh_from_db()
        self.assertEqual(jobs[0].status,'FAILED')
        self.assertEqual(jobs[1].status,'RUNNING')
