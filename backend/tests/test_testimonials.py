"""Testimonials: customers write theirs, super admins approve, the website shows only approved ones with consent."""
from fastapi.testclient import TestClient

from app.cli import main as cli
from app.main import app
from tests.conftest import Api

WORDS = "Lead Orbit brings every IndiaMART lead into one inbox and we reply in minutes now."


def root() -> Api:
    Api().register("root@example.com", "Platform Root")
    assert cli(["grant-admin", "root@example.com"]) == 0
    return Api().login("root@example.com")


def public() -> list[dict]:
    r = TestClient(app).get("/api/v1/public/testimonials")
    assert r.status_code == 200 and "max-age" in r.headers["cache-control"]
    return r.json()["items"]


def test_a_customer_writes_one_and_it_shows_only_after_approval(owner):
    me = owner.get("/testimonials/mine").json()
    assert me["testimonial"] is None and me["can_write"] is True and me["defaults"]["name"]
    r = owner.put("/testimonials/mine", json={"stars": 5, "text": WORDS, "name": "Asha Rao", "role": "Founder",
                                              "company": "Rao Realty", "consent": True})
    assert r.status_code == 200, r.text
    t = r.json()["testimonial"]
    assert t["status"] == "pending" and public() == []

    a = root()
    assert owner.patch(f"/admin/testimonials/{t['id']}", json={"status": "approved"}).status_code == 403
    listed = a.get("/admin/testimonials?status=pending").json()
    assert listed["counts"]["pending"] == 1 and listed["items"][0]["email"]
    assert a.patch(f"/admin/testimonials/{t['id']}", json={"status": "approved", "featured": True}).status_code == 200
    assert public() == [{"text": WORDS, "name": "Asha Rao", "role": "Founder · Rao Realty", "stars": 5}]

    # Any change goes back for review: the site never shows words that weren't approved.
    owner.put("/testimonials/mine", json={"stars": 4, "text": WORDS + " Great support.", "name": "Asha Rao",
                                          "consent": True})
    assert owner.get("/testimonials/mine").json()["testimonial"]["status"] == "pending" and public() == []


def test_without_consent_it_stays_private_feedback(owner):
    t = owner.put("/testimonials/mine", json={"stars": 3, "text": WORDS, "name": "Asha", "consent": False}).json()
    r = root().patch(f"/admin/testimonials/{t['testimonial']['id']}", json={"status": "approved"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "NO_CONSENT" and public() == []


def test_validation_and_removal(owner):
    for bad in ({"stars": 0, "text": WORDS, "name": "Asha"}, {"stars": 6, "text": WORDS, "name": "Asha"},
                {"stars": 5, "text": "Too short", "name": "Asha"}, {"stars": 5, "text": "x" * 501, "name": "Asha"}):
        assert owner.put("/testimonials/mine", json=bad).status_code == 422
    owner.put("/testimonials/mine", json={"stars": 5, "text": WORDS, "name": "Asha", "consent": True})
    assert owner.delete("/testimonials/mine").json() == {"deleted": True}
    assert owner.get("/testimonials/mine").json()["testimonial"] is None

