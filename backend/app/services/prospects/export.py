"""CSV and Excel exports of prospect companies: every field, where each value came from, the score breakdown, and
the data licences (OpenStreetMap ODbL, Wikidata CC0, Overture CDLA Permissive 2.0, GeoNames CC BY). Missing values
are written as "Not Found". Sample data is marked as such."""
import csv
import io
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.prospects import ProspectCompany, ProspectFact, ProspectPerson
from app.services.prospects.found import LICENCES
from app.services.prospects.service import EMAIL_ORDER, attribution

NF = "Not Found"
MAX_ROWS = 10_000
COLUMNS = [
    "Company", "Website", "Website source", "Phone (E.164)", "Phone type", "Phone source", "Other phones",
    "Address", "City", "Country", "Category", "Industry", "Employees", "Decision maker", "Title",
    "Decision maker source URL", "LinkedIn (person)", "Email", "Email status", "Email source", "Email source URL",
    "Other emails", "LinkedIn", "X / Twitter", "Facebook", "Instagram", "YouTube", "Careers page", "Open roles",
    "Lead score", "Score breakdown", "Crawl status", "Pages read", "Researched at", "Description", "Sources",
    "Data licences", "Sample data",
]


def _v(x) -> str:
    if x is None or x == "" or x == []:
        return NF
    if isinstance(x, datetime):
        return x.strftime("%Y-%m-%d %H:%M UTC")
    return str(x)


def _src(c: ProspectCompany, field: str) -> str | None:
    fs = (c.field_sources or {}).get(field) or {}
    if not fs:
        return None
    return " ".join(x for x in (fs.get("source"), fs.get("url")) if x)


def rows(db: Session, companies: list[ProspectCompany]) -> list[list[str]]:
    ids = [c.id for c in companies]
    people: dict[str, list[ProspectPerson]] = {}
    facts: dict[str, list[ProspectFact]] = {}
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        for p in db.scalars(select(ProspectPerson).where(ProspectPerson.company_id.in_(part),
                                                         ProspectPerson.status != "excluded")
                            .order_by(ProspectPerson.created_at)):
            people.setdefault(p.company_id, []).append(p)
        for f in db.scalars(select(ProspectFact).where(ProspectFact.company_id.in_(part))):
            facts.setdefault(f.company_id, []).append(f)
    out = []
    for c in companies:
        ppl = people.get(c.id, [])
        fx = facts.get(c.id, [])
        dm = next((p for p in ppl if p.full_name), None)
        be = min((p for p in ppl if p.email), key=lambda p: EMAIL_ORDER.get(p.email_status, 8), default=None)
        soc = {f.label: f.value for f in fx if f.kind == "social"}
        emails = sorted({f.value for f in fx if f.kind == "email" and f.source != "pattern"} - {be.email if be else ""})
        phones = sorted({f.value for f in fx if f.kind == "phone"} - {c.phone or ""})
        jobs = [f.value + (f" ({f.label})" if f.label else "") for f in fx if f.kind == "job"]
        careers = next((f.value for f in fx if f.kind == "careers"), None)
        breakdown = "; ".join(f"{r['label']} {r['points']}/{r['max']}" for r in c.score_breakdown or [])
        sources = "; ".join(f"{s.get('source')}:{s.get('ref')}" for s in c.sources or [] if s.get("source"))
        out.append([_v(x) for x in (
            c.name, c.website, _src(c, "website"), c.phone if c.phone_valid else None, c.phone_type,
            _src(c, "phone"), ", ".join(phones), c.address, c.city, c.country, c.category, c.industry, c.employees,
            dm.full_name if dm else None, dm.title if dm else None, dm.source_url if dm else None,
            dm.linkedin_url if dm else None, be.email if be else None, be.email_status if be else None,
            ("pattern guess (not found on the site)" if be.email_source == "pattern" else be.email_source)
            if be else None, be.email_source_url if be else None, ", ".join(emails), soc.get("linkedin"),
            soc.get("twitter"), soc.get("facebook"), soc.get("instagram"), soc.get("youtube"), careers,
            "; ".join(jobs[:10]), c.fit_score, breakdown, c.research_status, c.crawl_pages, c.researched_at,
            (c.description or "")[:500] or None, sources or c.source, " | ".join(attribution(c)),
            "yes" if c.source == "simulated" else "no",
        )])
    return out


def _safe(cell: str) -> str:
    """Spreadsheet formula injection: text starting with = + - @ is prefixed with a quote."""
    return "'" + cell if cell[:1] in ("=", "+", "-", "@") and not cell[1:2].isdigit() else cell


ATTRIBUTION_NOTE = ("Data sources and licences: " + " | ".join(LICENCES[k] for k in ("osm", "wikidata", "overture",
                                                                                         "geonames"))
                    + ". Website facts were read from each company's public pages (source URLs included). "
                      "Business contact data: use it lawfully (India DPDP Act) and honour opt-outs.")


def to_csv(db: Session, companies: list[ProspectCompany]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(COLUMNS)
    for r in rows(db, companies):
        w.writerow([_safe(x) for x in r])
    return ("﻿" + buf.getvalue()).encode("utf-8")


def to_xlsx(db: Session, companies: list[ProspectCompany]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Prospects"
    ws.append(COLUMNS)
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for r in rows(db, companies):
        ws.append([_safe(x) for x in r])
    ws.freeze_panes = "A2"
    att = wb.create_sheet("Attribution")
    att.append(["Source", "Licence / attribution"])
    for k in ("osm", "wikidata", "overture", "geonames", "website"):
        att.append([k, LICENCES[k]])
    att.append([])
    att.append(["Note", ATTRIBUTION_NOTE])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
