"""Which of the business's own numbers a call comes from.

* Lead Orbit provides no numbers. Each workspace connects its own Exotel, Plivo or Twilio account
  (services/voice/connections.py) and its numbers are listed as VoiceCallerId rows, each with a kind the business
  sets (India: 140-series for promotional calls, 160-series for service and transactional ones, or a regular
  number; US: local or toll-free).
* Every outbound call gets its caller number at dial time from pick_caller(): one of the workspace's outbound
  numbers in the destination country, of the kind the call category needs. The choice is stable per contact, so
  the same person always sees the same number on retries and later campaigns.
* In simulation mode a workspace without numbers calls from a made-up number, so campaigns can be tried before a
  provider is connected.
"""
import hashlib
import random
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.voice import VoiceCallerId, VoiceConnection

KINDS = {"IN": ("series_140", "series_160", "exophone"), "US": ("local", "toll_free")}
KIND_LABELS = {"series_140": "140-series (promotional)", "series_160": "160-series (service & transactional)",
               "exophone": "Regular number (service, transactional and test calls)",
               "local": "Local", "toll_free": "Toll-free"}
COUNTRY_NAME = {"IN": "India", "AE": "the UAE", "US": "the United States"}
PROVIDERS = ("exotel", "plivo", "twilio")  # accounts a business connects itself
CALL_PROVIDERS = (*PROVIDERS, "vobiz")  # + Lead Orbit's own (numbers bought in the app, services/voice/shop.py)
PLIVO_LIKE = ("plivo", "vobiz")  # same call API, callbacks and stream format


@dataclass(frozen=True)
class Caller:
    """The number a call comes from, and the provider account that places it."""
    number: str
    country: str
    kind: str
    provider: str  # exotel|plivo|twilio|simulation
    connection_id: str | None = None
    id: str | None = None  # the VoiceCallerId


def kinds_for(country: str | None, category: str) -> tuple[str, ...]:
    """Number kinds that may place this category of call to this country, in order of preference."""
    if country == "IN":
        # TRAI: promotional calls only from 140-series numbers. Service and transactional calls from 160-series
        # numbers (required for banks, insurers and government) or, for other businesses, a regular number.
        return ("series_140",) if category == "promotional" else ("series_160", "exophone")
    if country == "AE":
        return ("customer_uae",)  # UAE calls are switched off (VOICE_UAE_ENABLED)
    return ("local", "toll_free")


def test_kinds(country: str | None, category: str) -> tuple[str, ...]:
    """A test call rings your own phone (not a marketing call), so in India any of your numbers may place it."""
    kinds = kinds_for(country, category)
    if country in KINDS:
        kinds += tuple(k for k in KINDS[country] if k not in kinds)
    return kinds


def india_dlt_required() -> bool:
    """Calls to India need the business's TRAI DLT registration recorded (its provider registers the numbers)."""
    return True


def live_country(country: str | None) -> bool:
    """Kept for older callers: with the business's own numbers every supported market can be called."""
    return (country or "") in KINDS


def outbound_numbers(db: Session, application_id: str, country: str | None = None,
                     kinds: tuple[str, ...] | None = None) -> list[VoiceCallerId]:
    """The workspace's numbers that calls may come from (on a working connection), preferred kind first."""
    q = (select(VoiceCallerId).join(VoiceConnection, VoiceConnection.id == VoiceCallerId.connection_id)
         .where(VoiceCallerId.application_id == application_id, VoiceCallerId.outbound.is_(True),
                VoiceCallerId.status == "active", VoiceConnection.status == "active"))
    if country:
        q = q.where(VoiceCallerId.country == country)
    if kinds:
        q = q.where(VoiceCallerId.kind.in_(kinds))
    rows = list(db.scalars(q.order_by(VoiceCallerId.id)))
    if kinds:
        rows.sort(key=lambda n: (kinds.index(n.kind), n.id))
    return rows


def _simulated_number(country: str, kind: str, seed: str) -> str:
    r = random.Random(seed)  # noqa: S311 - simulated numbers only
    if country == "IN":
        return f"+91{'140' if kind == 'series_140' else '160'}{r.randint(1000000, 9999999)}"
    return f"+1{r.choice(('212', '312', '415', '512', '617'))}{r.randint(200, 999)}{r.randint(1000, 9999)}"


def pick_caller(db: Session, *, application_id: str, country: str | None, kind: str | tuple[str, ...],
                contact_id: str | None) -> Caller | None:
    """The workspace's number to call this contact from. Stable per contact: a hash of the contact id picks among
    the matching numbers (of the preferred kind) ordered by id."""
    if country not in KINDS:
        return None
    kinds = (kind,) if isinstance(kind, str) else tuple(kind)
    rows = outbound_numbers(db, application_id, country, kinds)
    if not rows:
        if settings.voice_live:
            return None
        return Caller(_simulated_number(country, kinds[0], application_id), country, kinds[0], "simulation")
    best = [n for n in rows if n.kind == rows[0].kind]
    h = int(hashlib.sha256((contact_id or "").encode()).hexdigest(), 16)
    n = best[h % len(best)]
    conn = db.get(VoiceConnection, n.connection_id)
    return Caller(n.number, n.country, n.kind, conn.provider if conn else "simulation",
                  conn.id if conn else None, n.id)


def availability(db: Session, application_id: str, country: str | None, category: str, ai: bool = False,
                 test: bool = False) -> str | None:
    """None when this workspace can place this category of call to this country; otherwise why not."""
    if country == "AE":
        from app.services import uae

        return uae.voice_blocked("AE") or ("UAE calls must come from your own licensed UAE number, which isn't "
                                           "supported yet.")
    if country not in KINDS:
        return "Calling is available to India and the United States."
    if not settings.voice_live:
        return None
    kinds = test_kinds(country, category) if test else kinds_for(country, category)
    if outbound_numbers(db, application_id, country, kinds):
        return None
    if not outbound_numbers(db, application_id, country):
        return (f"Connect your phone provider (Exotel, Plivo or Twilio) and add a number in "
                f"{COUNTRY_NAME[country]} to call from.")
    need = " or ".join(KIND_LABELS[k] for k in kinds)
    return f"None of your numbers in {COUNTRY_NAME[country]} can place these calls. You need: {need}."
