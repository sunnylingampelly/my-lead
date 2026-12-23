"""The Claude connector: OAuth discovery, Dynamic Client Registration, the consent step, PKCE codes, refresh token
rotation, revocation and disconnecting; the MCP endpoint (protocol, tools, errors), read-only connections, sales-rep
visibility, tenant isolation, members who leave, API keys on /mcp, and Starter organizations."""
import base64
import hashlib
import secrets
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select, update

from app.core.database import SessionLocal
from app.models import AuditLog, Contact, CrmNote
from app.models.connector import ConnectorGrant, OAuthClient
from app.services.connector.oauth import purge_old_records
from app.utils.time import utcnow
from tests.conftest import PASSWORD, Api, invite_and_join
from tests.test_quotes import ITEMS, _deal, _public
from tests.test_quotes import SETTINGS as QUOTE_SETTINGS

REDIRECT = "https://claude.ai/api/mcp/auth_callback"


def _register(a: Api, redirect_uris=(REDIRECT,), name="Claude"):
    return a.client.post("/api/v1/oauth/register", json={"client_name": name, "redirect_uris": list(redirect_uris),
                                                          "token_endpoint_auth_method": "none"})


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def _approve(a: Api, client_id: str, app_id: str, challenge: str, write=True, state="xyz"):
    return a.post("/oauth/authorize", json={
        "client_id": client_id, "redirect_uri": REDIRECT, "approve": True, "application_id": app_id,
        "allow_write": write, "code_challenge": challenge, "code_challenge_method": "S256", "state": state})


def _code_from(url: str) -> dict:
    assert url.startswith(REDIRECT), url
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


def _token(a: Api, **data):
    return a.client.post("/api/v1/oauth/token", data=data)


def connect(a: Api, app_id: str, write=True) -> dict:
    client_id = _register(a).json()["client_id"]
    verifier, challenge = _pkce()
    r = _approve(a, client_id, app_id, challenge, write)
    assert r.status_code == 200, r.text
    q = _code_from(r.json()["redirect_to"])
    assert q["state"] == "xyz"
    t = _token(a, grant_type="authorization_code", code=q["code"], redirect_uri=REDIRECT, client_id=client_id,
               code_verifier=verifier)
    assert t.status_code == 200, t.text
    return {**t.json(), "client_id": client_id}


def rpc(a: Api, token: str, method: str, params: dict | None = None, rid=1):
    body = {"jsonrpc": "2.0", "id": rid, "method": method}
    if params is not None:
        body["params"] = params
    return a.client.post("/mcp", json=body, headers={"Authorization": f"Bearer {token}"})


def call(a: Api, token: str, name: str, **args) -> dict:
    r = rpc(a, token, "tools/call", {"name": name, "arguments": args})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def ok(a: Api, token: str, name: str, **args) -> dict:
    res = call(a, token, name, **args)
    assert res["isError"] is False, res["content"][0]["text"]
    return res["structuredContent"]


# ------------------------------------------------------------------ discovery and the challenge

def test_discovery_documents_and_the_401_challenge(owner):
    a = owner
    pr = a.client.get("/.well-known/oauth-protected-resource").json()
    assert pr["resource"].endswith("/mcp") and pr["authorization_servers"]
    assert a.client.get("/.well-known/oauth-protected-resource/mcp").json() == pr
    md = a.client.get("/.well-known/oauth-authorization-server").json()
    assert md["issuer"] == pr["authorization_servers"][0]
    assert md["code_challenge_methods_supported"] == ["S256"]
    assert md["registration_endpoint"].endswith("/api/v1/oauth/register")
    assert md["token_endpoint"].endswith("/api/v1/oauth/token")
    assert md["authorization_endpoint"].endswith("/oauth/authorize")

    r = a.client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert r.status_code == 401
    assert 'resource_metadata="' in r.headers["www-authenticate"]
    assert "/.well-known/oauth-protected-resource" in r.headers["www-authenticate"]
    r = rpc(a, "lo_oat_nope", "tools/list")
    assert r.status_code == 401 and 'error="invalid_token"' in r.headers["www-authenticate"]
    assert rpc(a, a.token, "tools/list").status_code == 401  # the app's own session token is not accepted
    assert a.client.get("/mcp").status_code == 405


# ------------------------------------------------------------------ the whole flow, then the tools

def test_connect_and_use_the_tools(owner):
    a = owner
    app_id = a.app["id"]
    t = connect(a, app_id)
    assert t["token_type"] == "Bearer" and t["access_token"].startswith("lo_oat_")
    assert t["refresh_token"].startswith("lo_ort_") and t["scope"] == "read write" and t["expires_in"] == 3600
    with SessionLocal() as db:
        g = db.scalar(select(ConnectorGrant))
        assert g.access_hash != t["access_token"] and t["access_token"] not in (g.access_hash, g.refresh_hash)
    tok = t["access_token"]

    init = rpc(a, tok, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                      "clientInfo": {"name": "claude", "version": "1"}}).json()["result"]
    assert init["protocolVersion"] == "2025-06-18" and init["serverInfo"]["name"] == "lead-orbit"
    assert init["serverInfo"]["icons"][0]["src"].endswith("/icons/icon-192.png")
    assert "tools" in init["capabilities"]
    r = a.client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                      headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 202
    assert rpc(a, tok, "ping").json()["result"] == {}
    assert rpc(a, tok, "nope/what").json()["error"]["code"] == -32601

    tools = {x["name"]: x for x in rpc(a, tok, "tools/list").json()["result"]["tools"]}
    assert {"get_workspace", "search_contacts", "save_contact", "update_deal"} <= set(tools)
    assert tools["search_contacts"]["annotations"]["readOnlyHint"] is True
    assert tools["save_contact"]["annotations"]["readOnlyHint"] is False
    assert not any(w in n for n in tools for w in ("send", "delete", "campaign"))

    ws = ok(a, tok, "get_workspace")
    assert ws["workspace"]["id"] == app_id and ws["you"]["id"] == a.user["id"] and ws["access"] == ["read", "write"]
    pipeline = next(p for p in ws["pipelines"] if p["is_default"])  # where a deal without pipeline_id goes
    won = next(s for s in pipeline["stages"] if s["kind"] == "won")

    saved = ok(a, tok, "save_contact", first_name="Asha", email="asha@example.com", company="Kite", tags=["Hot"])
    assert saved["created"] is True and saved["contact"]["tags"] == ["Hot"]
    cid = saved["contact"]["id"]
    again = ok(a, tok, "save_contact", email="ASHA@example.com", city="Pune")
    assert again["created"] is False and again["contact"]["id"] == cid and again["contact"]["city"] == "Pune"
    assert call(a, tok, "save_contact", first_name="No identity")["isError"] is True

    found = ok(a, tok, "search_contacts", query="asha")
    assert found["total"] == 1 and found["items"][0]["id"] == cid
    assert ok(a, tok, "search_contacts", tag="Hot")["total"] == 1
    assert ok(a, tok, "search_contacts", tag="Cold")["total"] == 0

    ok(a, tok, "add_tags", contact_id=cid, tags=["Webinar"])
    note = ok(a, tok, "add_note", contact_id=cid, body="Wants a demo next week")["note"]
    with SessionLocal() as db:
        assert db.get(CrmNote, note["id"]).author_id == a.user["id"]  # works as the person who connected
    deal = ok(a, tok, "create_deal", title="Kite annual plan", amount=50000, contact_id=cid)["deal"]
    assert deal["status"] == "open" and deal["contact_id"] == cid
    task = ok(a, tok, "create_task", title="Send proposal", contact_id=cid, type="email",
              due_at="2030-01-01T10:00:00Z")["task"]
    assert ok(a, tok, "complete_task", task_id=task["id"])["task"]["status"] == "done"

    moved = ok(a, tok, "update_deal", deal_id=deal["id"], stage_id=won["id"])["deal"]
    assert moved["status"] == "won" and moved["stage_id"] == won["id"]
    assert ok(a, tok, "list_deals", status="won")["total"] == 1
    summary = ok(a, tok, "pipeline_summary")
    assert any(s["stage_id"] == won["id"] and s["deals"] == 1 for s in summary["stages"])

    detail = ok(a, tok, "get_contact", contact_id=cid)
    assert detail["contact"]["email"] == "asha@example.com" and len(detail["contact"]["tags"]) == 2
    assert "guardian_email" not in detail["contact"] and "is_minor" not in detail["contact"]
    assert [d["id"] for d in detail["deals"]] == [deal["id"]]
    assert detail["recent_notes"][0]["body"] == "Wants a demo next week"
    assert ok(a, tok, "get_deal", deal_id=deal["id"])["deal"]["stage_history"]

    # Bad input is a tool error Claude can read, not a protocol failure.
    bad = call(a, tok, "create_task", title="")
    assert bad["isError"] is True and bad["content"][0]["text"]
    assert call(a, tok, "get_contact", contact_id="missing")["isError"] is True
    assert call(a, tok, "update_contact", contact_id=cid, nickname="x")["isError"] is True
    assert call(a, tok, "no_such_tool")["isError"] is True
    assert ok(a, tok, "list_forms")["forms"] == []
    assert ok(a, tok, "list_bookings")["total"] == 0
    assert ok(a, tok, "list_tasks", status="all")["total"] == 1


# ------------------------------------------------------------------ the OAuth rules

def test_registration_pkce_codes_and_redirects(owner):
    a = owner
    app_id = a.app["id"]
    assert _register(a, ["http://evil.example.com/cb"]).json()["error"] == "invalid_redirect_uri"
    # Only Claude's own hosts (and localhost): a look-alike app can't collect a consent.
    assert _register(a, ["https://attacker.example/cb"]).json()["error"] == "invalid_redirect_uri"
    assert _register(a, ["https://claude.a\u0456/api/mcp/auth_callback"]).json()["error"] == "invalid_redirect_uri"
    assert _register(a, ["https://claude.com/api/mcp/auth_callback"]).status_code == 201
    assert _register(a, []).status_code == 400
    assert _register(a, ["http://localhost:33418/callback"]).status_code == 201
    client_id = _register(a).json()["client_id"]

    # The consent page: the client and its exact redirect URI must match the registration.
    info = a.get("/oauth/authorize-info", params={"client_id": client_id, "redirect_uri": REDIRECT})
    assert info.status_code == 200 and info.json()["client"]["name"] == "Claude"
    assert [w["id"] for w in info.json()["workspaces"]] == [app_id] and info.json()["workspaces"][0]["can_write"]
    bad = a.get("/oauth/authorize-info", params={"client_id": client_id, "redirect_uri": REDIRECT + "x"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "OAUTH_BAD_REDIRECT"
    assert a.get("/oauth/authorize-info", params={"client_id": "nope", "redirect_uri": REDIRECT}).status_code == 422
    assert a.client.get("/api/v1/oauth/authorize-info",
                        params={"client_id": client_id, "redirect_uri": REDIRECT}).status_code == 401

    verifier, challenge = _pkce()
    r = a.post("/oauth/authorize", json={"client_id": client_id, "redirect_uri": REDIRECT, "approve": True,
                                         "application_id": app_id})
    assert r.status_code == 422 and r.json()["error"]["code"] == "OAUTH_PKCE_REQUIRED"
    denied = a.post("/oauth/authorize", json={"client_id": client_id, "redirect_uri": REDIRECT, "approve": False,
                                              "state": "s1"}).json()["redirect_to"]
    assert _code_from(denied) == {"error": "access_denied", "error_description": "The person declined", "state": "s1"}

    code = _code_from(_approve(a, client_id, app_id, challenge).json()["redirect_to"])["code"]
    wrong = _token(a, grant_type="authorization_code", code=code, redirect_uri=REDIRECT, client_id=client_id,
                   code_verifier=_pkce()[0])
    assert wrong.status_code == 400 and wrong.json()["error"] == "invalid_grant"
    # A code works once, even after a failed attempt.
    again = _token(a, grant_type="authorization_code", code=code, redirect_uri=REDIRECT, client_id=client_id,
                   code_verifier=verifier)
    assert again.json()["error"] == "invalid_grant"
    code = _code_from(_approve(a, client_id, app_id, challenge).json()["redirect_to"])["code"]
    other = _register(a).json()["client_id"]
    assert _token(a, grant_type="authorization_code", code=code, redirect_uri=REDIRECT, client_id=other,
                  code_verifier=verifier).json()["error"] == "invalid_grant"
    assert _token(a, grant_type="password").json()["error"] in ("unsupported_grant_type", "invalid_client")
    assert _token(a, grant_type="client_credentials", client_id=client_id).json()["error"] == "unsupported_grant_type"


def test_refresh_rotates_and_revoke_ends_the_connection(owner):
    a = owner
    t = connect(a, a.app["id"])
    r = _token(a, grant_type="refresh_token", refresh_token=t["refresh_token"], client_id=t["client_id"])
    assert r.status_code == 200, r.text
    t2 = r.json()
    assert t2["access_token"] != t["access_token"] and t2["refresh_token"] != t["refresh_token"]
    assert rpc(a, t["access_token"], "tools/list").status_code == 401  # the old access token is replaced
    assert rpc(a, t2["access_token"], "tools/list").status_code == 200
    reuse = _token(a, grant_type="refresh_token", refresh_token=t["refresh_token"], client_id=t["client_id"])
    assert reuse.status_code == 400 and reuse.json()["error"] == "invalid_grant"

    assert a.client.post("/api/v1/oauth/revoke", data={"token": t2["refresh_token"]}).status_code == 200
    assert rpc(a, t2["access_token"], "tools/list").status_code == 401
    assert a.client.post("/api/v1/oauth/revoke", data={"token": "unknown"}).status_code == 200

    # Changing the password signs connected apps out too.
    t3 = connect(a, a.app["id"])
    assert rpc(a, t3["access_token"], "ping").status_code == 200
    r = a.post("/users/me/password", json={"current_password": PASSWORD, "new_password": "An0therSecretPass"})
    assert r.status_code == 200, r.text
    assert rpc(a, t3["access_token"], "ping").status_code == 401
    assert _token(a, grant_type="refresh_token", refresh_token=t3["refresh_token"]).json()["error"] == "invalid_grant"


def test_connections_are_listed_and_can_be_disconnected(owner):
    a = owner
    app_id = a.app["id"]
    t = connect(a, app_id, write=False)
    info = a.get(f"/apps/{app_id}/connector").json()
    assert info["mcp_url"].endswith("/mcp")
    [c] = info["connections"]
    assert c["client_name"] == "Claude" and c["scopes"] == ["read"] and c["user"]["id"] == a.user["id"]
    t_again = connect(a, app_id)  # a second client (another registration) is a second connection
    assert len(a.get(f"/apps/{app_id}/connector").json()["connections"]) == 2
    assert rpc(a, t["access_token"], "ping").status_code == 200

    viewer = invite_and_join(a, "viewer@example.com", "viewer", [app_id])
    assert viewer.get(f"/apps/{app_id}/connector").json()["connections"] == []  # only their own
    assert viewer.delete(f"/apps/{app_id}/connector/connections/{c['id']}").status_code == 403

    assert a.delete(f"/apps/{app_id}/connector/connections/{c['id']}").status_code == 204
    assert rpc(a, t["access_token"], "ping").status_code == 401
    assert rpc(a, t_again["access_token"], "ping").status_code == 200
    assert a.delete(f"/apps/{app_id}/connector/connections/{c['id']}").status_code == 404


# ------------------------------------------------------------------ what a connection may do

def test_read_only_connection_has_no_write_tools(owner):
    a = owner
    tok = connect(a, a.app["id"], write=False)["access_token"]
    names = {x["name"] for x in rpc(a, tok, "tools/list").json()["result"]["tools"]}
    assert "search_contacts" in names and not names & {"save_contact", "create_deal", "add_note", "update_deal"}
    res = call(a, tok, "save_contact", email="x@example.com")
    assert res["isError"] is True and "Allow changes" in res["content"][0]["text"]
    assert ok(a, tok, "get_workspace")["access"] == ["read"]


def test_viewer_can_only_read_and_sales_rep_sees_only_own_records(owner):
    a = owner
    app_id = a.app["id"]
    otok = connect(a, app_id)["access_token"]
    ok(a, otok, "save_contact", email="owners@example.com", first_name="Owned")

    viewer = invite_and_join(a, "viewer@example.com", "viewer", [app_id])
    ws = viewer.get("/oauth/authorize-info", params={"client_id": _register(a).json()["client_id"],
                                                     "redirect_uri": REDIRECT}).json()["workspaces"]
    assert ws[0]["can_write"] is False
    vt = connect(viewer, app_id, write=True)  # asks for write, gets read
    assert vt["scope"] == "read"
    assert ok(viewer, vt["access_token"], "search_contacts")["total"] == 1

    rep = invite_and_join(a, "rep@example.com", "sales_rep", [app_id])
    rt = connect(rep, app_id)["access_token"]
    assert ok(rep, rt, "search_contacts")["total"] == 0
    with SessionLocal() as db:
        hidden = db.scalar(select(Contact.id).where(Contact.email == "owners@example.com"))
    assert call(rep, rt, "get_contact", contact_id=hidden)["isError"] is True
    assert call(rep, rt, "add_note", contact_id=hidden, body="x")["isError"] is True
    mine = ok(rep, rt, "save_contact", email="reps@example.com")["contact"]
    assert mine["owner_id"] == rep.user["id"]
    assert [c["id"] for c in ok(rep, rt, "search_contacts")["items"]] == [mine["id"]]
    assert call(rep, rt, "list_form_submissions", form_id="x")["isError"] is True
    assert ok(rep, rt, "get_workspace")["you"]["sees_only_own_records"] is True


def test_other_tenants_and_members_who_leave(owner):
    a = owner
    other = Api().register("other@example.com", "Otto Other")
    other.org = other.create_org("Other Co")
    other.app = other.create_app(other.org["id"], "Other App")
    otok = connect(other, other.app["id"])["access_token"]
    with_contact = ok(a, connect(a, a.app["id"])["access_token"], "save_contact", email="mine@example.com")
    assert call(other, otok, "get_contact", contact_id=with_contact["contact"]["id"])["isError"] is True
    assert ok(other, otok, "search_contacts")["total"] == 0
    # Nobody can approve a connection to a workspace they don't belong to.
    _, challenge = _pkce()
    assert _approve(other, _register(other).json()["client_id"], a.app["id"], challenge).status_code == 404

    rep = invite_and_join(a, "rep@example.com", "sales_rep", [a.app["id"]])
    rt = connect(rep, a.app["id"])["access_token"]
    assert rpc(rep, rt, "ping").status_code == 200
    members = a.get(f"/organizations/{a.org['id']}/members").json()["items"]
    member = next(m for m in members if m["user"]["email"] == "rep@example.com")
    assert a.delete(f"/organizations/{a.org['id']}/members/{member['id']}").status_code in (200, 204)
    assert rpc(rep, rt, "ping").status_code == 401


def test_api_keys_work_on_mcp(owner):
    a = owner
    r = a.post(f"/apps/{a.app['id']}/developers/keys", json={"name": "Claude Code", "scopes": ["read", "write"]})
    key = r.json()["key"]
    names = {x["name"] for x in rpc(a, key, "tools/list").json()["result"]["tools"]}
    assert "save_contact" in names
    assert ok(a, key, "get_workspace")["workspace"]["id"] == a.app["id"]
    assert ok(a, key, "save_contact", email="key@example.com")["created"] is True
    ro = a.post(f"/apps/{a.app['id']}/developers/keys", json={"name": "RO", "scopes": ["read"]}).json()["key"]
    assert "save_contact" not in {x["name"] for x in rpc(a, ro, "tools/list").json()["result"]["tools"]}


@pytest.mark.real_plans
def test_connector_works_on_starter(owner):
    a = owner  # a new organization is on Starter
    tok = connect(a, a.app["id"])["access_token"]
    assert ok(a, tok, "save_contact", email="starter@example.com")["created"] is True
    # API keys stay a Pro feature, on /mcp too.
    r = a.post(f"/apps/{a.app['id']}/developers/keys", json={"name": "K", "scopes": ["read"]})
    assert r.status_code in (402, 403, 422)


# ------------------------------------------------------------------ hardening

def test_a_reused_refresh_token_ends_the_connection(owner):
    a = owner
    t = connect(a, a.app["id"])
    t2 = _token(a, grant_type="refresh_token", refresh_token=t["refresh_token"], client_id=t["client_id"]).json()
    # Straight after a swap, the old token is only refused (the client may be retrying): the connection lives on.
    early = _token(a, grant_type="refresh_token", refresh_token=t["refresh_token"], client_id=t["client_id"])
    assert early.json()["error"] == "invalid_grant"
    assert rpc(a, t2["access_token"], "ping").status_code == 200
    # Later, a copy of the old token in use means someone else holds it: the whole connection ends.
    with SessionLocal() as db:
        db.execute(update(ConnectorGrant).values(rotated_at=utcnow() - timedelta(minutes=5)))
        db.commit()
    late = _token(a, grant_type="refresh_token", refresh_token=t["refresh_token"], client_id=t["client_id"])
    assert late.json()["error"] == "invalid_grant"
    assert rpc(a, t2["access_token"], "ping").status_code == 401
    assert _token(a, grant_type="refresh_token", refresh_token=t2["refresh_token"]).json()["error"] == "invalid_grant"
    with SessionLocal() as db:
        ended = db.scalar(select(AuditLog).where(AuditLog.action == "connector.disconnected"))
        assert ended is not None and "used again" in ended.summary


def test_changes_are_audited_as_made_via_claude(owner):
    a = owner
    tok = connect(a, a.app["id"])["access_token"]
    c = ok(a, tok, "save_contact", email="via@example.com", first_name="Via")["contact"]
    ok(a, tok, "search_contacts", query="via")  # reads are not logged
    with SessionLocal() as db:
        rows = list(db.scalars(select(AuditLog).where(AuditLog.action == "connector.change")))
        assert len(rows) == 1
        row = rows[0]
        assert row.summary == "Save a contact via Claude" and row.actor_user_id == a.user["id"]
        assert row.target_type == "contact" and row.target_id == c["id"]
        assert row.meta["tool"] == "save_contact" and "via@example.com" not in str(row.meta)  # no field values

    # A password change ends the connection, and says so in the audit log.
    r = a.post("/users/me/password", json={"current_password": PASSWORD, "new_password": "An0therSecretPass"})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        ended = db.scalar(select(AuditLog).where(AuditLog.action == "connector.disconnected"))
        assert ended is not None and "the password was changed" in ended.summary


def test_admins_can_turn_ai_connectors_off(owner):
    a = owner
    app_id = a.app["id"]
    tok = connect(a, app_id)["access_token"]
    viewer = invite_and_join(a, "viewer@example.com", "viewer", [app_id])
    assert viewer.put(f"/apps/{app_id}/connector/settings", json={"enabled": False}).status_code == 403
    info = a.get(f"/apps/{app_id}/connector").json()
    assert info["enabled"] is True and info["can_manage"] is True
    assert viewer.get(f"/apps/{app_id}/connector").json()["can_manage"] is False

    assert a.put(f"/apps/{app_id}/connector/settings", json={"enabled": False}).json() == {"enabled": False}
    r = rpc(a, tok, "tools/list")
    assert r.status_code == 403 and "turned off AI connectors" in r.json()["error"]["message"]
    key = a.post(f"/apps/{app_id}/developers/keys", json={"name": "K", "scopes": ["read"]}).json()["key"]
    assert rpc(a, key, "tools/list").status_code == 403  # API keys on /mcp too
    client_id = _register(a).json()["client_id"]
    ws = a.get("/oauth/authorize-info", params={"client_id": client_id, "redirect_uri": REDIRECT}).json()
    assert ws["workspaces"][0]["connectors_enabled"] is False
    r = _approve(a, client_id, app_id, _pkce()[1])
    assert r.status_code == 403 and r.json()["error"]["code"] == "CONNECTORS_OFF"

    a.put(f"/apps/{app_id}/connector/settings", json={"enabled": True})
    assert rpc(a, tok, "tools/list").status_code == 200  # the connection works again
    with SessionLocal() as db:
        assert db.scalar(select(AuditLog).where(AuditLog.action == "connector.setting_changed")) is not None


def test_protocol_version_origin_and_resource_checks(owner):
    a = owner
    t = connect(a, a.app["id"])
    auth = {"Authorization": f"Bearer {t['access_token']}"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    assert a.client.post("/mcp", json=body, headers={**auth, "MCP-Protocol-Version": "2025-06-18"}).status_code == 200
    bad = a.client.post("/mcp", json=body, headers={**auth, "MCP-Protocol-Version": "1999-01-01"})
    assert bad.status_code == 400 and "Unsupported" in bad.json()["error"]["message"]
    assert a.client.post("/mcp", json=body, headers={**auth, "Origin": "https://evil.example"}).status_code == 403
    assert a.client.post("/mcp", json=body, headers={**auth, "Origin": "https://claude.ai"}).status_code == 200
    assert a.client.post("/mcp", json=body, headers={**auth, "Origin": "http://localhost:6274"}).status_code == 200

    # RFC 8707: a token may only be asked for this server's /mcp.
    resource = a.client.get("/.well-known/oauth-protected-resource").json()["resource"]
    r = _token(a, grant_type="refresh_token", refresh_token=t["refresh_token"], resource="https://evil.example/mcp")
    assert r.json()["error"] == "invalid_target"
    r = _token(a, grant_type="refresh_token", refresh_token=t["refresh_token"], resource=resource)
    assert r.status_code == 200, r.text
    client_id = _register(a).json()["client_id"]
    r = a.post("/oauth/authorize", json={"client_id": client_id, "redirect_uri": REDIRECT, "approve": True,
                                         "application_id": a.app["id"], "code_challenge": _pkce()[1],
                                         "code_challenge_method": "S256", "resource": "https://evil.example/mcp"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "OAUTH_INVALID_TARGET"


def test_quote_tools(owner):
    a = owner
    a.base = f"/apps/{a.app['id']}"
    a.c = f"{a.base}/crm"
    a.patch(f"{a.c}/quote-settings", json=QUOTE_SETTINGS)
    d = _deal(a)
    draft = a.post(f"{a.c}/deals/{d['id']}/quotes", json={"items": ITEMS}).json()
    sent = a.post(f"{a.c}/deals/{d['id']}/quotes", json={"items": ITEMS}).json()
    a.post(f"{a.c}/quotes/{sent['id']}/send")
    _public(f"quotes/{sent['public_url'].rsplit('/', 1)[1]}/accept", method="POST", data={"name": "Ravi"})

    tok = connect(a, a.app["id"], write=False)["access_token"]  # quotes are readable on a read-only connection
    names = {x["name"] for x in rpc(a, tok, "tools/list").json()["result"]["tools"]}
    assert {"list_quotes", "get_quote"} <= names
    every = ok(a, tok, "list_quotes")
    assert every["total"] == 2 and {q["id"] for q in every["items"]} == {draft["id"], sent["id"]}
    assert [q["id"] for q in ok(a, tok, "list_quotes", status="draft")["items"]] == [draft["id"]]
    unpaid = ok(a, tok, "list_quotes", payment="unpaid")["items"]
    assert [q["id"] for q in unpaid] == [sent["id"]] and unpaid[0]["payment"]["status"] == "pending"
    assert ok(a, tok, "list_quotes", payment="paid")["total"] == 0
    assert [q["id"] for q in ok(a, tok, "list_quotes", query=sent["number"])["items"]] == [sent["id"]]
    assert call(a, tok, "list_quotes", status="nope")["isError"] is True
    full = ok(a, tok, "get_quote", quote_id=sent["id"])
    assert full["quote"]["status"] == "accepted" and full["quote"]["items"] and full["quote"]["total"] > 0
    assert "public_url" not in full["quote"] and full["payments"] and "url" not in full["payments"][0]
    assert call(a, tok, "get_quote", quote_id="missing")["isError"] is True

    rep = invite_and_join(a, "rep@example.com", "sales_rep", [a.app["id"]])
    rt = connect(rep, a.app["id"])["access_token"]
    assert ok(rep, rt, "list_quotes")["total"] == 0  # the deal is the owner's
    assert call(rep, rt, "get_quote", quote_id=sent["id"])["isError"] is True


def test_old_connector_records_are_purged(owner):
    a = owner
    t = connect(a, a.app["id"])
    old = connect(a, a.app["id"])
    unused = _register(a).json()["client_id"]
    fresh = _register(a).json()["client_id"]
    long_ago = utcnow() - timedelta(days=60)
    with SessionLocal() as db:
        db.execute(update(ConnectorGrant).where(ConnectorGrant.client_id == old["client_id"])
                   .values(revoked_at=long_ago))
        db.execute(update(OAuthClient).where(OAuthClient.client_id.in_([unused, old["client_id"]]))
                   .values(created_at=long_ago))
        db.commit()
        out = purge_old_records(db)
        db.commit()
        # The ended connection goes. Its client was used recently, so it stays; the never-used old one goes.
        assert out["grants"] == 1 and out["clients"] == 1
        left = set(db.scalars(select(OAuthClient.client_id)))
    assert {t["client_id"], fresh, old["client_id"]} <= left and unused not in left

    # A client in the middle of signing in (a code was just issued) is never purged.
    pending = _register(a).json()["client_id"]
    with SessionLocal() as db:
        db.execute(update(OAuthClient).where(OAuthClient.client_id == pending).values(created_at=long_ago))
        db.commit()
    assert _approve(a, pending, a.app["id"], _pkce()[1]).status_code == 200
    with SessionLocal() as db:
        purge_old_records(db)
        db.commit()
        assert db.scalar(select(OAuthClient.id).where(OAuthClient.client_id == pending)) is not None
    assert rpc(a, t["access_token"], "ping").status_code == 200
