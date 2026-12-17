"""Charge usage to wallets and release holds of finished campaigns."""
from app.workers.celery_app import celery_app


@celery_app.task(name="app.tasks.billing.settle_usage")
def settle_usage() -> dict:
    from app.services.billing.wallet import run_settlement

    return run_settlement()


@celery_app.task(name="app.tasks.billing.renew_subscriptions")
def renew_subscriptions() -> dict:
    from app.services.billing.subscriptions import run_renewals

    return run_renewals()


@celery_app.task(name="app.tasks.billing.wallet_runway_alerts")
def wallet_runway_alerts() -> int:
    """Warn owners whose credit runs out within a few days at the recent pace."""
    from app.core.database import SessionLocal
    from app.services.billing.wallet import run_runway_alerts

    with SessionLocal() as db:
        return run_runway_alerts(db)


@celery_app.task(name="app.tasks.billing.run_autopay")
def run_autopay() -> dict:
    """UPI AutoPay: raise the wallet top-ups that are due (Pro renewals the wallet cannot cover, low balances)."""
    from app.services.billing.autopay import run_autopay as run

    return run()
