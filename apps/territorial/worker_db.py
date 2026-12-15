"""Explicit connection boundaries for the CLI worker, never for HTTP requests."""
from contextlib import contextmanager
from contextvars import ContextVar

from django.db import connections

_worker = ContextVar('territorial_worker', default=False)


def refresh_worker_connections():
    if not _worker.get():
        return
    for conn in connections.all():
        # No commit/rollback of callers' transactions; TestCase also uses an outer atomic block.
        if not conn.in_atomic_block and conn.connection is not None and conn.get_autocommit():
            conn.close()


@contextmanager
def worker_connection_scope():
    token = _worker.set(True)
    try:
        refresh_worker_connections()
        yield
    finally:
        try:
            refresh_worker_connections()
        finally:
            _worker.reset(token)
