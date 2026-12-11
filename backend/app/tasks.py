import logging

from celery import Celery

from .config import settings
from .db import SessionLocal
from .pipeline import run_pipeline

log = logging.getLogger(__name__)

celery_app = Celery("docintel", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(task_acks_late=True, worker_prefetch_multiplier=1, task_time_limit=3600,
                       task_soft_time_limit=3300, task_track_started=True)


def run_in_session(doc_id: int):
    with SessionLocal() as db:
        run_pipeline(db, doc_id)


@celery_app.task(name="process_document")
def process_document_task(doc_id: int):
    run_in_session(doc_id)


def enqueue(doc_id: int, background=None):
    """Celery/Redis in production; in-process BackgroundTasks when CELERY_EAGER=1 (dev/tests)."""
    if settings.celery_eager:
        if background is not None:
            background.add_task(run_in_session, doc_id)
        else:
            run_in_session(doc_id)
    else:
        process_document_task.delay(doc_id)
