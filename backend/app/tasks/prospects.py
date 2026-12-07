"""Celery tasks for prospecting (queue "prospects"): the scheduler tick, one search run (discovery), and one
company's website research (the polite crawler). Crawls wait on robots.txt Crawl-delay, so they run apart from
the default queue."""
from app.workers.celery_app import celery_app


@celery_app.task(name="app.tasks.prospects.prospects_tick")
def prospects_tick() -> dict:
    from app.services.prospects.engine import tick

    return tick()


@celery_app.task(name="app.tasks.prospects.run_search_task")
def run_search_task(search_id: str) -> None:
    from app.services.prospects.engine import run_now

    run_now(search_id)


@celery_app.task(name="app.tasks.prospects.research_company", soft_time_limit=600, time_limit=660)
def research_company(company_id: str) -> None:
    from app.services.prospects.engine import research_by_id

    research_by_id(company_id)
