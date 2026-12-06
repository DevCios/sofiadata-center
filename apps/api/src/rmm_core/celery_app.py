from __future__ import annotations

from celery import Celery
from kombu import Exchange, Queue

from rmm_core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "rmm_core",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
)

default_exchange = Exchange("rmm_default", type="direct")
dlq_exchange = Exchange("rmm_dlq", type="direct")

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_soft_time_limit=120,
    task_time_limit=180,
    task_queues=(
        Queue("default", default_exchange, routing_key="default"),
        Queue("dead_letter", dlq_exchange, routing_key="dead_letter"),
    ),
    task_default_queue="default",
    task_default_exchange="rmm_default",
    task_default_routing_key="default",
    beat_schedule={
        "mark-stale-devices-offline": {
            "task": "rmm_core.devices.mark_stale_devices_offline",
            "schedule": 60.0,
        },
        "expire-stale-job-runs": {
            "task": "rmm_core.automation.expire_stale_job_runs",
            "schedule": 60.0,
        },
        "promote-due-scheduled-jobs": {
            "task": "rmm_core.automation.promote_due_scheduled_jobs",
            "schedule": 30.0,
        },
        "ticket-sla-sweep": {
            "task": "rmm_core.tickets.sla_sweep",
            "schedule": 60.0,
        },
        "tickets-from-critical-alerts": {
            "task": "rmm_core.tickets.auto_tickets_for_alerts",
            "schedule": 60.0,
        },
        "report-schedules": {
            "task": "rmm_core.reports.run_due_schedules",
            "schedule": 60.0,
        },
        "asset-warranty-sweep": {
            "task": "rmm_core.assets.warranty_sweep",
            "schedule": 3600.0,
        },
        "report-retention": {
            "task": "rmm_core.reports.purge_expired",
            "schedule": 3600.0,
        },
    },
    imports=(
        "rmm_core.modules.devices.tasks",
        "rmm_core.modules.automation.tasks",
        "rmm_core.modules.tickets.tasks",
        "rmm_core.modules.reporting.tasks",
        "rmm_core.modules.assets.tasks",
    ),
)
