"""Celery application shared by the worker and beat (scheduler) services."""
from celery import Celery
from celery.schedules import crontab
from celery.signals import beat_init, celeryd_init, task_failure, task_prerun

from app.core.config import settings
from app.core.logging import configure_logging

configure_logging(settings.LOG_LEVEL, settings.LOG_JSON)

celery_app = Celery(
    "signalcraft",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["app.tasks.system_email", "app.tasks.maintenance", "app.tasks.imports", "app.tasks.email", "app.tasks.sms",
             "app.tasks.voice", "app.tasks.automation", "app.tasks.billing", "app.tasks.payments", "app.tasks.crm",
             "app.tasks.chat", "app.tasks.ai_team", "app.tasks.prospects", "app.tasks.outreach", "app.tasks.webhooks",
             "app.tasks.web_push", "app.tasks.lead_sources", "app.tasks.booking",
             "app.tasks.privacy", "app.tasks.ops", "app.tasks.whatsapp", "app.tasks.domains"],
)

celery_app.conf.update(
    task_always_eager=settings.CELERY_TASK_ALWAYS_EAGER,
    task_eager_propagates=False,
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    result_expires=3600,
    timezone="UTC",
    enable_utc=True,
    # Reliability: acknowledge only after the task finished so a crashed worker's task is redelivered.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    task_default_queue="default",
    task_routes={
        "app.tasks.system_email.*": {"queue": "email"},
        "app.tasks.maintenance.*": {"queue": "default"},
        "app.tasks.ops.*": {"queue": "default"},
        "app.tasks.imports.*": {"queue": "imports"},
        "app.tasks.email.*": {"queue": "campaigns"},
        "app.tasks.sms.*": {"queue": "campaigns"},
        "app.tasks.whatsapp.process_meta_webhook": {"queue": "webhooks"},
        "app.tasks.whatsapp.*": {"queue": "campaigns"},
        "app.tasks.voice.*": {"queue": "campaigns"},
        "app.tasks.domains.*": {"queue": "default"},
        "app.tasks.automation.*": {"queue": "campaigns"},
        "app.tasks.crm.*": {"queue": "default"},
        "app.tasks.chat.*": {"queue": "default"},
        "app.tasks.web_push.*": {"queue": "default"},
        "app.tasks.lead_sources.*": {"queue": "default"},
        "app.tasks.booking.*": {"queue": "default"},
        "app.tasks.ai_team.*": {"queue": "default"},
        "app.tasks.billing.*": {"queue": "default"},
        "app.tasks.payments.*": {"queue": "webhooks"},
        "app.tasks.webhooks.*": {"queue": "webhooks"},
        "app.tasks.prospects.*": {"queue": "prospects"},
        "app.tasks.outreach.*": {"queue": "prospects"},
    },
    beat_schedule={
        # Operations: the API watches this heartbeat to notice a stopped worker or scheduler.
        "ops-heartbeat": {
            "task": "app.tasks.ops.heartbeat",
            "schedule": 60.0,
        },
        # Uploads finished backups to S3, prunes old copies and alerts on late or failed backups.
        "ops-backups": {
            "task": "app.tasks.ops.backups_tick",
            "schedule": crontab(minute="*/15"),
        },
        "prospects-tick": {
            "task": "app.tasks.prospects.prospects_tick",
            "schedule": 60.0,
        },
        # Cold email from customers' own mailboxes: sends due steps (caps, windows, spacing) and reads replies.
        "outreach-tick": {
            "task": "app.tasks.outreach.outreach_tick",
            "schedule": 60.0,
        },
        "outreach-poll-mailboxes": {
            "task": "app.tasks.outreach.poll_outreach_mailboxes",
            "schedule": crontab(minute="*/5"),
        },
        "dispatch-due-email-campaigns": {
            "task": "app.tasks.email.dispatch_due_email_campaigns",
            "schedule": 60.0,
        },
        "resend-email-to-non-openers": {
            "task": "app.tasks.email.resend_to_non_openers",
            "schedule": crontab(minute="*/10"),
        },
        "decide-email-ab-tests": {
            "task": "app.tasks.email.decide_ab_tests",
            "schedule": 60.0,
        },
        "dispatch-due-whatsapp-campaigns": {
            "task": "app.tasks.whatsapp.dispatch_due_whatsapp_campaigns",
            "schedule": 60.0,
        },
        "dispatch-due-sms-campaigns": {
            "task": "app.tasks.sms.dispatch_due_sms_campaigns",
            "schedule": 60.0,
        },
        "poll-sns-sms-receipts": {
            "task": "app.tasks.sms.poll_sns_receipts",
            "schedule": 60.0,
        },
        "dispatch-due-voice-campaigns": {
            "task": "app.tasks.voice.dispatch_due_voice_campaigns",
            "schedule": 30.0,
        },
        "sweep-ai-calls": {
            "task": "app.tasks.voice.sweep_ai_calls",
            "schedule": 300.0,
        },
        # Domains bought in Lead Orbit: settle unclear purchases, reminders (30/7/1 days), auto-renew from the wallet.
        "renew-domains": {
            "task": "app.tasks.domains.renew_domains",
            "schedule": crontab(minute=35),
        },
        # Websites: verify domains people connect from elsewhere (hourly) and notice ones that stop pointing here.
        "check-site-domains": {
            "task": "app.tasks.domains.check_site_domains",
            "schedule": crontab(minute=50),
        },
        # Monthly rent of numbers bought in Lead Orbit (each is due 30 days after the last payment).
        "renew-bought-voice-numbers": {
            "task": "app.tasks.voice.renew_bought_numbers",
            "schedule": crontab(minute=20),
        },
        "retry-webhook-deliveries": {
            "task": "app.tasks.webhooks.retry_webhook_deliveries",
            "schedule": 60.0,
        },
        # Each IndiaMART source is pulled every INDIAMART_PULL_INTERVAL_MINUTES; the tick only finds the due ones.
        "indiamart-pull-tick": {
            "task": "app.tasks.lead_sources.indiamart_pull_tick",
            "schedule": 60.0,
        },
        "facebook-leads-poll": {
            "task": "app.tasks.lead_sources.facebook_leads_poll",
            "schedule": crontab(minute="*/5"),
        },
        "booking-reminders": {
            "task": "app.tasks.booking.booking_reminders",
            "schedule": crontab(minute="*/5"),
        },
        # Lead Orbit Meet: no-shows 10 minutes after the start, attendance once a meeting is over.
        "meeting-sweep": {
            "task": "app.tasks.booking.meeting_sweep",
            "schedule": crontab(minute="*/2"),
        },
        "crm-tick": {
            "task": "app.tasks.crm.crm_tick",
            "schedule": 60.0,
        },
        "chat-tick": {
            "task": "app.tasks.chat.chat_tick",
            "schedule": 60.0,
        },
        "ai-team-tick": {
            "task": "app.tasks.ai_team.ai_team_tick",
            "schedule": 60.0,
        },
        "automation-tick": {
            "task": "app.tasks.automation.automation_tick",
            "schedule": 20.0,
        },
        "settle-usage": {
            "task": "app.tasks.billing.settle_usage",
            "schedule": 60.0,
        },
        "reconcile-payments": {
            "task": "app.tasks.payments.reconcile_pending_payments",
            "schedule": crontab(minute="*/5"),
        },
        "upi-autopay": {
            "task": "app.tasks.billing.run_autopay",
            "schedule": crontab(minute="7,37"),
        },
        "wallet-runway-alerts": {
            "task": "app.tasks.billing.wallet_runway_alerts",
            "schedule": crontab(minute=30, hour=3),  # 09:00 IST
        },
        "renew-subscriptions": {
            "task": "app.tasks.billing.renew_subscriptions",
            "schedule": crontab(minute="*/10"),
        },
        "check-sender-domains": {
            "task": "app.tasks.email.check_sender_domains",
            "schedule": crontab(minute=23, hour=2),
        },
        "resume-stalled-imports": {
            "task": "app.tasks.imports.resume_stalled_imports",
            "schedule": crontab(minute="*/5"),
        },
        "purge-import-row-data": {
            "task": "app.tasks.maintenance.purge_import_row_data",
            "schedule": crontab(minute=43, hour=3),
        },
        # DPDP retention policy (off unless an application turns it on): hourly, so the 48-hour notice holds.
        "privacy-retention": {
            "task": "app.tasks.privacy.retention_tick",
            "schedule": crontab(minute=37),
        },
        # DPDP deadlines: privacy request reminders (14 and 3 days, overdue) and the 72-hour breach report.
        "privacy-deadlines": {
            "task": "app.tasks.privacy.deadlines_tick",
            "schedule": crontab(minute=22),
        },
        "sync-site-assistant-knowledge": {
            "task": "app.tasks.maintenance.sync_site_assistant_knowledge",
            "schedule": crontab(minute=7, hour="*/6"),
        },
        "purge-old-support-tickets": {
            "task": "app.tasks.maintenance.purge_old_support_tickets",
            "schedule": crontab(minute=51, hour=3),
        },
        "purge-expired-auth-records": {
            "task": "app.tasks.maintenance.purge_expired_auth_records",
            "schedule": crontab(minute=17, hour="*/6"),
        },
        # Agencies: weekly and monthly client reports, due at 09:00 in each workspace's time zone.
        "send-client-reports": {
            "task": "app.tasks.maintenance.send_client_reports",
            "schedule": crontab(minute=3),
        },
        # White label: verify new custom domains (hourly) and notice ones that stop pointing here (daily).
        "recheck-agency-domains": {
            "task": "app.tasks.maintenance.recheck_agency_domains",
            "schedule": crontab(minute=41),
        },
        # Agencies: archived clients are deleted 90 days after archiving (a reminder goes a week before). Daily.
        "purge-archived-clients": {
            "task": "app.tasks.maintenance.purge_archived_clients",
            "schedule": crontab(minute=23, hour=4),
        },
        "reward-referrals": {
            "task": "app.tasks.maintenance.reward_referrals",
            "schedule": crontab(minute=41, hour=5),
        },
    },
)

# Outbound webhooks: collect CRM events from every session the worker uses (see services/developers/events.py).
from app.services.developers import events as _webhook_events  # noqa: E402,F401


@celeryd_init.connect
def _sentry_worker(**_kw):
    """Report errors from background jobs (campaign sends, imports, webhooks...) to Sentry, as the API does."""
    from app.core.error_reporting import init_error_reporting

    init_error_reporting("worker")


@beat_init.connect
def _sentry_scheduler(**_kw):
    from app.core.error_reporting import init_error_reporting

    init_error_reporting("scheduler")


@task_prerun.connect
def _platform_keys(**_kw):
    """Keys changed in Admin > Keys reach the worker too: re-read at most every 30 seconds, before a task."""
    from app.services.ops import platform_keys as secrets

    secrets.maybe_refresh(background=False)


@task_failure.connect
def _alert_on_task_failure(sender=None, exception=None, **_kw):
    """A job that failed for good (after its retries) emails the platform administrators (throttled)."""
    try:
        from app.services.ops.alerts import report_exception

        report_exception("task", exception or Exception("unknown"), getattr(sender, "name", "unknown"))
    except Exception:  # never let alerting break the worker
        import logging

        logging.getLogger(__name__).exception("ops_task_failure_alert_failed")
