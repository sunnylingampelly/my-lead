"""Talking to Meta for Facebook & Instagram lead ads: Facebook Login (the Pages a person manages), subscribing a Page
to lead events, reading a lead and listing a Page's lead forms and their leads.

Secrets never go in a URL (URLs end up in logs): the app secret and codes are sent as form data, tokens as a bearer
header. `SimulatedLeads` has the same methods, never makes a network call, and returns a test Page whose leads are
made up (used before Meta approves the app, and in tests)."""
import json
import uuid
from datetime import datetime
from urllib.parse import urlencode

from app.core.config import settings
from app.providers.whatsapp.client import MetaError, _client, _error, graph_url
from app.utils.time import utcnow

LEAD_FIELDS = "id,created_time,field_data,form_id,ad_id,ad_name,adset_name,campaign_name,platform,is_organic"


def login_url(redirect_uri: str, state: str) -> str:
    """Facebook Login for the Page connection (a Facebook Login for Business configuration, or plain scopes)."""
    q = {"client_id": settings.META_APP_ID, "redirect_uri": redirect_uri, "state": state, "response_type": "code"}
    if settings.META_LEADS_CONFIG_ID:
        q["config_id"] = settings.META_LEADS_CONFIG_ID
    else:
        q["scope"] = settings.META_LEADS_SCOPES
    return f"https://www.facebook.com/{settings.META_GRAPH_VERSION}/dialog/oauth?{urlencode(q)}"


def _token_call(data: dict) -> str:
    with _client() as c:
        r = c.post(graph_url("oauth/access_token"), data=data)
    if r.status_code != 200:
        raise _error(r)
    token = (r.json() or {}).get("access_token")
    if not token:
        raise MetaError("Meta didn't return an access token", "no_token")
    return str(token)


def exchange_code(code: str, redirect_uri: str) -> str:
    """The person's long-lived user token (Page tokens made from it don't expire)."""
    short = _token_call({"client_id": settings.META_APP_ID, "client_secret": settings.META_APP_SECRET, "code": code,
                         "redirect_uri": redirect_uri})
    return _token_call({"grant_type": "fb_exchange_token", "client_id": settings.META_APP_ID,
                        "client_secret": settings.META_APP_SECRET, "fb_exchange_token": short})


def _get(path: str, token: str, params: dict | None = None) -> dict:
    with _client() as c:
        r = c.get(graph_url(path), params=params or {}, headers={"Authorization": f"Bearer {token}"})
    if r.status_code >= 400:
        raise _error(r)
    return r.json() or {}


def managed_pages(user_token: str) -> list[dict]:
    """[{id, name, access_token}] for the Pages the person can manage leads for."""
    out: list[dict] = []
    data = _get("me/accounts", user_token, {"fields": "id,name,access_token,tasks", "limit": 100})
    for p in data.get("data") or []:
        tasks = set(p.get("tasks") or [])
        if p.get("access_token") and (not tasks or tasks & {"MANAGE", "ADVERTISE", "MODERATE"}):
            out.append({"id": str(p["id"]), "name": str(p.get("name") or p["id"]), "access_token": p["access_token"]})
    return out


class MetaLeads:
    simulated = False

    def __init__(self, page_id: str, page_token: str):
        self.page_id, self.token = page_id, page_token

    def subscribe(self) -> None:
        with _client() as c:
            r = c.post(graph_url(f"{self.page_id}/subscribed_apps"), data={"subscribed_fields": "leadgen"},
                       headers={"Authorization": f"Bearer {self.token}"})
        if r.status_code >= 400:
            raise _error(r)

    def unsubscribe(self) -> None:
        with _client() as c:
            r = c.delete(graph_url(f"{self.page_id}/subscribed_apps"), headers={"Authorization": f"Bearer {self.token}"})
        if r.status_code >= 400:
            raise _error(r)

    def lead(self, leadgen_id: str) -> dict:
        return _get(str(leadgen_id), self.token, {"fields": LEAD_FIELDS})

    def forms(self) -> list[dict]:
        data = _get(f"{self.page_id}/leadgen_forms", self.token, {"fields": "id,name,status", "limit": 100})
        return [{"id": str(f["id"]), "name": f.get("name") or f["id"], "status": f.get("status")}
                for f in data.get("data") or []]

    def form_leads(self, form_id: str, since: datetime, limit: int = 500) -> list[dict]:
        """Leads on a form created after `since` (newest first, as Meta returns them), up to `limit`."""
        flt = json.dumps([{"field": "time_created", "operator": "GREATER_THAN", "value": int(since.timestamp())}])
        out: list[dict] = []
        params: dict = {"fields": LEAD_FIELDS, "filtering": flt, "limit": 100}
        path = f"{form_id}/leads"
        while len(out) < limit:
            data = _get(path, self.token, params)
            out += data.get("data") or []
            after = ((data.get("paging") or {}).get("cursors") or {}).get("after")
            if not after or not (data.get("paging") or {}).get("next"):
                break
            params = {**params, "after": after}
        return out[:limit]


class SimulatedLeads:
    """A test Page. Every lead it returns is made up; nothing reaches Meta."""
    simulated = True
    FORM = {"id": "sim-form-1", "name": "Test lead form", "status": "ACTIVE"}

    def __init__(self, page_id: str = "sim-page", page_token: str = ""):
        self.page_id = page_id

    def subscribe(self) -> None:
        return None

    def unsubscribe(self) -> None:
        return None

    @staticmethod
    def sample(leadgen_id: str | None = None, platform: str = "fb") -> dict:
        n = uuid.uuid4().hex[:4]
        return {"id": leadgen_id or f"sim-lead-{uuid.uuid4().hex[:12]}", "created_time": utcnow().isoformat(),
                "form_id": SimulatedLeads.FORM["id"], "ad_name": "Test ad", "campaign_name": "Test campaign",
                "platform": platform, "is_organic": False,
                "field_data": [{"name": "full_name", "values": [f"Test Lead {n}"]},
                               {"name": "email", "values": [f"test.lead.{n}@example.com"]},
                               {"name": "phone_number", "values": [f"+9198765{int(n, 16) % 100000:05d}"]},
                               {"name": "city", "values": ["Pune"]},
                               {"name": "what_are_you_looking_for?", "values": ["A 2BHK flat"]}]}

    def lead(self, leadgen_id: str) -> dict:
        return self.sample(leadgen_id)

    def forms(self) -> list[dict]:
        return [dict(self.FORM)]

    def form_leads(self, form_id: str, since: datetime, limit: int = 500) -> list[dict]:
        return []


def for_page(page) -> "MetaLeads | SimulatedLeads":
    from app.core.crypto import decrypt_str

    if page.simulated or not settings.lead_ads_live or not page.page_token_encrypted:
        return SimulatedLeads(page.page_id or "sim-page")
    return MetaLeads(page.page_id, decrypt_str(page.page_token_encrypted))
