"""Invitation emails: the Team page sees whether each one went out, and an admin can copy the link to share it
themselves when the email doesn't arrive."""
from app.providers.email.base import SendResult
from tests.conftest import Api, mailbox, token_from_last_email


def _invite(owner, email="sam@example.com"):
    r = owner.post(f"/organizations/{owner.org['id']}/invitations", json={"email": email, "role": "admin"})
    assert r.status_code == 201, r.text
    return r.json()


def test_status_is_recorded_and_listed(owner):
    inv = _invite(owner)
    # Tests use the simulation provider: nothing leaves the machine, and the Team page says so.
    assert inv["email_status"] == "simulated" and inv["email_sent_at"] and inv["link_shared"] is False
    listed = owner.get(f"/organizations/{owner.org['id']}/invitations").json()
    assert listed[0]["email_status"] == "simulated"


def test_failed_delivery_is_shown(owner, monkeypatch):
    from app.providers.email.simulation import SimulationEmailProvider

    monkeypatch.setattr(SimulationEmailProvider, "send", lambda self, m: SendResult(
        accepted=False, provider="smtp", error_code="auth_failed", permanent_failure=True))
    inv = _invite(owner)
    assert inv["email_status"] == "failed" and inv["email_error"] == "auth_failed"


def test_copied_link_joins_but_does_not_verify_the_inbox(owner):
    inv = _invite(owner)
    emailed = token_from_last_email("sam@example.com", "/invite")
    r = owner.post(f"/organizations/{owner.org['id']}/invitations/{inv['id']}/link")
    assert r.status_code == 200, r.text
    token = r.json()["url"].split("token=", 1)[1]
    from urllib.parse import unquote

    token = unquote(token)
    # The emailed link was replaced.
    assert Api().post("/invitations/preview", json={"token": emailed}).status_code == 404
    sam = Api().register("sam@example.com", "Sam", verify=False, invitation_token=token)
    assert sam.user["email_verified"] is False
    # So they get a verification code to confirm it (not a welcome email saying it's confirmed).
    assert token_from_last_email("sam@example.com", "/verify-email")
    assert not [m for m in mailbox("sam@example.com") if m["subject"].startswith("Welcome")]
    assert sam.post("/auth/verify-email", json={"token": token_from_last_email("sam@example.com", "/verify-email")}).status_code == 200
    members = owner.get(f"/organizations/{owner.org['id']}/members").json()
    emails = str(members)
    assert "sam@example.com" in emails
    assert owner.get(f"/organizations/{owner.org['id']}/invitations").json() == []


def test_only_inviters_can_copy_links(owner):
    inv = _invite(owner)
    r = Api().register("x@example.com").post(f"/organizations/{owner.org['id']}/invitations/{inv['id']}/link")
    assert r.status_code in (403, 404)
