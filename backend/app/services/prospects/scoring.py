"""Lead score for a prospect company (0-100), with every factor shown to the user.

| factor                  | max | how                                                                        |
|-------------------------|-----|----------------------------------------------------------------------------|
| website                 | 10  | a website is known (from a source, or a guess the homepage confirmed)      |
| business email          | 20  | named person's published address 20, shared inbox / free mail 10, guess 5  |
| email domain receives   | 10  | the best address's domain has MX (or A fallback)                           |
| phone                   | 10  | a valid phone number (libphonenumber)                                      |
| decision maker          | 15  | wanted title 15, owner/leadership 12, other titled person 8                |
| hiring                  | 10  | hiring for the wanted roles 10, open roles 7, careers page / "hiring" 4    |
| matches the search      | 15  | business type 8, location 4, size 3 (or "size not published": 0)          |
| fresh data              | 10  | researched in the last 30 days 10, 90 days 5                               |
"""
from datetime import timedelta

from app.services.prospects.found import size_matches
from app.utils.time import utcnow

GOOD_EMAIL = ("valid_domain", "verified")
SHARED_EMAIL = ("role", "risky")


def breakdown(c, people: list, codes: set[str], criteria: dict | None, phone_valid: bool | None = None) -> list[dict]:
    criteria = criteria or {}
    rows: list[dict] = []

    def add(code: str, label: str, points: int, mx: int, detail: str):
        rows.append({"code": code, "label": label, "points": points, "max": mx, "detail": detail})

    add("website", "Website found", 10 if c.domain else 0, 10, c.domain or "Not Found")

    emailed = [p for p in people if p.email and p.status != "excluded"]
    named = [p for p in emailed if p.full_name and p.email_source == "published" and p.email_status in GOOD_EMAIL
             and not (p.email_checks or {}).get("free_mail")]
    shared = [p for p in emailed if p.email_source == "published" and p.email_status in GOOD_EMAIL + SHARED_EMAIL]
    guesses = [p for p in emailed if p.email_status in ("pattern_guess", "guess")]
    if named:
        add("email", "Business email", 20, 20, f"Published address of {named[0].full_name}")
    elif shared:
        add("email", "Business email", 10, 20, "Shared inbox or free-mail address only")
    elif guesses:
        add("email", "Business email", 5, 20, "Only a pattern guess")
    else:
        add("email", "Business email", 0, 20, "Not Found")

    mx_ok = [p for p in emailed if (p.email_checks or {}).get("mx") or (p.email_checks or {}).get("a_fallback")
             or p.email_status == "verified"]
    add("mx", "Email domain receives mail", 10 if mx_ok else 0, 10,
        "MX records found" if mx_ok else ("No mail servers" if emailed else "No email to check"))

    pv = c.phone_valid if phone_valid is None else phone_valid
    add("phone", "Valid phone number", 10 if pv else 0, 10, c.phone if pv else "Not Found")

    titles = [t.lower() for t in criteria.get("titles") or [] if t]
    dms = [p for p in people if p.full_name and p.title and p.status != "excluded"]
    wanted = [p for p in dms if titles and any(t in p.title.lower() for t in titles)]
    senior = [p for p in dms if p.seniority in ("owner", "exec")]
    if wanted:
        add("decision_maker", "Decision maker with title", 15, 15, f"{wanted[0].full_name}, {wanted[0].title}")
    elif senior:
        add("decision_maker", "Decision maker with title", 12, 15, f"{senior[0].full_name}, {senior[0].title}")
    elif dms:
        add("decision_maker", "Decision maker with title", 8, 15, f"{dms[0].full_name}, {dms[0].title}")
    else:
        add("decision_maker", "Decision maker with title", 0, 15, "Not Found")

    if "hiring_match" in codes:
        add("hiring", "Hiring signals", 10, 10, "Hiring for the roles you asked for")
    elif "hiring" in codes:
        add("hiring", "Hiring signals", 7, 10, "Open roles published")
    elif codes & {"careers_page", "hiring_text"}:
        add("hiring", "Hiring signals", 4, 10, "Careers page or \"we're hiring\"")
    else:
        add("hiring", "Hiring signals", 0, 10, "Not Found")

    cat = 8 if c.matched_keyword and (c.category or "").lower() == c.matched_keyword.lower() else \
        4 if c.matched_keyword else 0
    cities = {(loc.get("city") or "").strip().lower() for loc in criteria.get("locations") or []}
    loc = 4 if (c.city or "").strip().lower() in cities or not any(cities) else 2 if c.city else 0
    size = criteria.get("size")
    sm = size_matches(size, c.employees)
    sz = 3 if (not size or sm) else 0
    add("criteria", "Matches your search", cat + loc + sz, 15,
        "; ".join(x for x in (
            "business type matched" if cat == 8 else "name matched the keyword" if cat else "type not confirmed",
            "in the city searched" if loc == 4 else "location not confirmed",
            None if not size else (f"{c.employees} employees" if sm else
                                   "size not published" if sm is None else f"{c.employees} employees (outside {size})"),
        ) if x))

    at = c.researched_at
    now = utcnow()
    fresh = 10 if at and at >= now - timedelta(days=30) else 5 if at and at >= now - timedelta(days=90) else 0
    add("freshness", "Fresh data", fresh, 10, "Researched recently" if fresh == 10 else
        "Researched over a month ago" if fresh else "Not researched yet")
    return rows


def total(rows: list[dict]) -> int:
    return max(0, min(100, sum(r["points"] for r in rows)))
