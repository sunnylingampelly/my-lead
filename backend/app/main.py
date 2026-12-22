"""FastAPI application factory."""
import threading
import time
import uuid

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.public_api import PUBLIC_API_PREFIX
from app.api.v1.router import api_router
from app.core.config import settings
from app.core.cookie_domain import SharedCookieDomain
from app.core.embed import cors_headers, is_embed_path
from app.core.errors import register_error_handlers
from app.core.host_org import HostOrg
from app.core.logging import configure_logging, get_logger

log = get_logger("http")


def _start_local_scheduler() -> None:
    """Without Celery Beat (docker-less development), check for due scheduled campaigns and deferred
    SMS (quiet hours, retries) every 20 seconds."""
    import threading

    def loop():
        import time as _t

        from app.services.automation.engine import tick as automation_tick
        from app.services.billing.subscriptions import run_renewals
        from app.services.billing.wallet import run_settlement
        from app.services.email.engine import dispatch_due
        from app.services.sms.engine import dispatch_due as dispatch_due_sms
        from app.services.voice.engine import dispatch_due as dispatch_due_voice
        from app.services.whatsapp.campaigns import dispatch_due as dispatch_due_whatsapp
        from app.tasks.crm import crm_tick
        from app.tasks.sms import poll_sns_receipts
        from app.tasks.voice import sweep_ai_calls

        ticks = 0
        while True:
            try:
                dispatch_due()
                dispatch_due_sms()
                dispatch_due_voice()
                dispatch_due_whatsapp()
                automation_tick()
                run_settlement()
                if ticks % 3 == 0:  # about once a minute
                    poll_sns_receipts()
                    crm_tick()
                    from app.services.chat.conversations import tick_job as chat_tick

                    chat_tick()
                    from app.services.ai_team.runner import tick as ai_team_tick

                    ai_team_tick()
                    from app.services.prospects.engine import tick as prospects_tick

                    prospects_tick()
                    from app.services.developers.webhooks import retry_due

                    retry_due()
                if ticks % 15 == 0:  # about every five minutes: AI calls whose results are missing
                    sweep_ai_calls()
                if ticks % 30 == 0:  # about every 10 minutes
                    run_renewals()
            except Exception:
                log.exception("local_scheduler_error")
            ticks += 1
            _t.sleep(20)

    threading.Thread(target=loop, daemon=True, name="local-scheduler").start()


def _init_error_reporting() -> None:
    """Send unhandled errors to Sentry when SENTRY_DSN is set (see app.core.error_reporting: no personal
    data, no request bodies, credential headers scrubbed, environment and release tagged)."""
    from app.core.error_reporting import init_error_reporting

    init_error_reporting()


def _watch() -> None:
    """Every few minutes, check in the background that the worker and scheduler are still alive. Also picks up
    platform keys changed in Admin > Keys (at most every 30 seconds, off the request path)."""
    from app.services.ops import backups
    from app.services.ops import platform_keys as secrets

    secrets.maybe_refresh()

    if time.time() - backups._last_watch >= backups.WATCH_EVERY:
        threading.Thread(target=backups.watchdog, daemon=True).start()


def create_app() -> FastAPI:
    configure_logging(settings.LOG_LEVEL, settings.LOG_JSON)
    _init_error_reporting()
    app = FastAPI(
        title=f"{settings.APP_NAME} API",
        version="0.1.0",
        description="Multi-tenant marketing automation platform. All tenant data lives under an application "
                    "the caller must be a member of. Errors use the envelope "
                    '`{"error": {"code", "message", "details", "request_id"}}`.',
        openapi_url=f"{settings.API_V1_PREFIX}/openapi.json",
        docs_url="/docs",
        redoc_url="/redoc",
    )

    # Cookies shared by the website and the app host when COOKIE_DOMAIN is set.
    app.add_middleware(SharedCookieDomain)
    # On an agency's own address, only that agency's organization (core/host_org.py).
    app.add_middleware(HostOrg)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", "Idempotency-Key"],
        expose_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        _watch()
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        request.state.request_id = request_id[:64]
        structlog.contextvars.bind_contextvars(request_id=request.state.request_id)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            structlog.contextvars.clear_contextvars()
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        if not is_embed_path(request.url.path):
            # Embed pages (forms, chat widget) are framed by customers' sites and set CSP frame-ancestors.
            response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if request.url.path.startswith((settings.API_V1_PREFIX, PUBLIC_API_PREFIX)):
            response.headers.setdefault("Cache-Control", "no-store")
        elapsed = round((time.perf_counter() - start) * 1000, 1)
        if request.url.path.startswith(settings.API_V1_PREFIX):
            from app.core.metrics import observe, path_group

            observe(request.method, path_group(request.url.path), response.status_code, elapsed)
        log.info("request", method=request.method, path=request.url.path, status=response.status_code,
                 duration_ms=elapsed, request_id=request.state.request_id)
        return response

    @app.middleware("http")
    async def embed_cors(request: Request, call_next):
        # Outermost: embed endpoints are called from any website (see app/core/embed.py). Answer their
        # preflights here, before the app-wide CORS policy (own frontend only) can refuse them.
        if not is_embed_path(request.url.path):
            return await call_next(request)
        origin = request.headers.get("origin")
        if request.method == "OPTIONS" and request.headers.get("access-control-request-method"):
            return Response(status_code=204, headers=cors_headers(origin))
        response = await call_next(request)
        for k, v in cors_headers(origin).items():
            response.headers[k] = v
        if "access-control-allow-credentials" in response.headers:
            del response.headers["access-control-allow-credentials"]
        return response

    @app.on_event("startup")
    def _resume_local_jobs():
        # Without Celery, jobs run in API threads and stop when the server restarts. Resume them.
        if settings.CELERY_TASK_ALWAYS_EAGER and settings.ENVIRONMENT == "development":
            try:
                from app.tasks.email import resume_sending_campaigns
                from app.tasks.imports import resume_stalled_imports
                from app.tasks.sms import resume_sms_campaigns
                from app.tasks.voice import resume_voice_campaigns
                from app.tasks.whatsapp import resume_whatsapp_campaigns

                resume_stalled_imports(stale_after_minutes=0)
                resume_sending_campaigns()
                resume_sms_campaigns()
                resume_voice_campaigns()
                resume_whatsapp_campaigns()
                _start_local_scheduler()
            except Exception:
                log.exception("resume_local_jobs_failed")

    register_error_handlers(app)
    app.include_router(api_router, prefix=settings.API_V1_PREFIX)
    from app.api.public_api import router as public_api_router
    from app.services.developers import events as _webhook_events  # noqa: F401 - collect CRM events for webhooks

    app.include_router(public_api_router, prefix=PUBLIC_API_PREFIX)  # REST API for API keys
    from app.api.embed_chat import router as embed_chat_router

    app.include_router(embed_chat_router)  # /embed/chat.js and the chat widget's iframe page
    from app.api.embed_forms import router as embed_forms_router

    app.include_router(embed_forms_router)  # /embed/forms.js, lead form iframe and hosted pages
    from app.api.embed_booking import router as embed_booking_router

    app.include_router(embed_booking_router)  # /embed/booking.js, booking pages and their manage links
    from app.api.connector import root as connector_root

    app.include_router(connector_root)  # /mcp and its OAuth discovery documents (the Claude connector)
    return app


app = create_app()
