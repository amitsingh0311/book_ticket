"""Background tasks share one Flask app and connection pool per worker process."""
from functools import lru_cache
from os import getpid

from app.factory import create_app


@lru_cache(maxsize=1)
def _app_for_process(pid):
    return create_app()


def worker_app():
    # Never reuse a parent process database pool after Celery forks.
    return _app_for_process(getpid())
