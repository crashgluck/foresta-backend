"""Reserve SQLite's writer before reading in a BRIFO write transaction.

SQLite cannot wait when upgrading a deferred read transaction while another
writer is committing. IMMEDIATE avoids that lock-upgrade deadlock. Other
database engines retain their normal transactional behavior.
"""
from functools import wraps
from django.db import transaction


def atomic_brifo(method):
    @wraps(method)
    def wrapped(*args, **kwargs):
        connection = transaction.get_connection()
        connection.ensure_connection()
        previous = getattr(connection, 'transaction_mode', None)
        change_mode = connection.vendor == 'sqlite' and not connection.in_atomic_block
        if change_mode:
            connection.transaction_mode = 'IMMEDIATE'
        try:
            with transaction.atomic():
                return method(*args, **kwargs)
        finally:
            if change_mode:
                connection.transaction_mode = previous
    return wrapped
