"""Shared voice test helpers: connect a business's own phone provider account and numbers (as the business would,
through the API; simulation mode never calls the provider)."""


def answered_ago(call_id: str, seconds: int) -> None:
    """Pretend the call was answered this long ago (billed talk time can't exceed the time since the answer)."""
    from datetime import timedelta

    from app.core.database import SessionLocal
    from app.models.voice import VoiceCall
    from app.utils.time import utcnow

    with SessionLocal() as db:
        db.get(VoiceCall, call_id).answered_at = utcnow() - timedelta(seconds=seconds)
        db.commit()


def connect_provider(api, provider: str = "exotel", numbers: list[tuple[str, str]] = (), **creds) -> dict:
    """Connect a provider account to api.v's workspace and add numbers [(number, kind)]. Returns the connection."""
    fields = {"exotel": {"account_sid": "acme1", "api_key": "key123", "api_token": "tok-secret"},
              "plivo": {"auth_id": "MAPLIVO123", "auth_token": "plivo-secret"},
              "twilio": {"account_sid": "AC123", "auth_token": "twilio-secret"}}[provider]
    r = api.post(f"{api.v}/connections", json={"provider": provider, "credentials": {**fields, **creds}})
    assert r.status_code == 201, r.text
    conn = r.json()
    for number, kind in numbers:
        n = api.post(f"{api.v}/connections/{conn['id']}/numbers", json={"number": number, "kind": kind})
        assert n.status_code == 201, n.text
    return api.get(f"{api.v}/connections").json()["items"][-1]
