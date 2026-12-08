import logging

from celery import signals

from app.core.logging import configure_logging, logger


def configure_worker_telemetry(level: str):
    @signals.setup_logging.connect(weak=False)
    def setup(**_):
        configure_logging(level)
        # Celery traceback and task records can contain broker URLs and task values.
        celery_logger = logging.getLogger("celery")
        celery_logger.handlers = [logging.NullHandler()]
        celery_logger.propagate = False

    @signals.worker_ready.connect(weak=False)
    def worker_ready(**_):
        logger.info("worker_ready")

    @signals.beat_init.connect(weak=False)
    def beat_ready(**_):
        logger.info("scheduler_started")

    @signals.task_postrun.connect(weak=False)
    def task_finished(sender=None, state=None, **_):
        if state not in {"SUCCESS", "FAILURE", "RETRY", "REVOKED"}:
            return
        task = getattr(sender, "name", "")
        if not task.startswith("operate_ai."):
            return
        log = logger.info if state == "SUCCESS" else logger.warning
        log("job_finished", extra={"task": task, "outcome": state.lower()})

    @signals.after_task_publish.connect(weak=False)
    def published(sender=None, **_):
        if isinstance(sender, str) and sender.startswith("operate_ai."):
            logger.info("job_dispatched", extra={"task": sender})
