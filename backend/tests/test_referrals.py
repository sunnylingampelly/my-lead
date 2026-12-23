"""Referrals: a link brings a new business, its first real top-up qualifies it, and after the hold both wallets
get non-refundable credit (services/referrals.py)."""
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.billing import WalletTransaction
from app.models.payment import Payment, PaymentRefund
from app.models.referral import Referral
from app.providers import payments as pp
from app.services import referral_checks as rc
from app.services import referrals
from app.services.billing import refunds
from app.services.crm.companies import GSTIN_CHARS
from app.utils.time import utcnow
from tests.conftest import Api, invite_and_join
from tests.test_invoices import PROFILE
from tests.test_razorpay_flow import root, rzp, seller_details  # noqa: F401 - fixtures

PANS = iter(f"AB{c}DE{n:04d}F" for c in "CDEFGHJKLMNP" for n in range(1000, 1100))


def _gstin(pan: str, state: str = "27") -> str:
    """A valid GSTIN (state + PAN + entity + Z + check character)."""
    body = f"{state}{pan}1Z"
    total = 0
    for i, ch in enumerate(body):
        product = GSTIN_CHARS.index(ch) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return body + GSTIN_CHARS[(36 - total % 36) % 36]


def _india(email: str, name: str, org: str, ref: str | None = None, pan: str | None = None,
           address: str | None = None) -> Api:
    """A verified owner and an Indian organization with its own billing details (tax ID, email, address)."""
    a = Api().register(email, name)
    body = {"name": org, "country": "IN", **({"referral_code": ref} if ref else {})}
    r = a.post("/organizations", json=body)
    assert r.status_code == 201, r.text
    a.org = r.json()
    a.b = f"/organizations/{a.org['id']}/billing"
    slug = org.lower().replace(" ", "")
    profile = {**PROFILE, "legal_name": f"{org} Pvt Ltd", "gstin": _gstin(pan or next(PANS)),
               "email": f"accounts@{slug}.example", "address": address or f"{len(slug)} {org} Road\nAndheri"}
    r = a.put(f"{a.b}/profile", json=profile)
    assert r.status_code == 200, r.text
    return a


def _pay(a: Api, fake, amount: str) -> str:
    """A Razorpay top-up the customer completes (the same path as a real payment)."""
    r = a.post(f"{a.b}/checkout", json={"amount": amount})
    assert r.status_code == 200, r.text
    pid, lid = r.json()["id"], f"plink_{len(fake.links)}"
    fake.pay(lid, {"method": "upi", "vpa": "x@okicici"})
    with SessionLocal() as db:
        p = db.get(Payment, pid)
        p.meta = {**p.meta, "synced_at": (utcnow() - timedelta(minutes=1)).isoformat()}
        db.commit()
    sig = pp.hmac.new(b"secret", f"{lid}|{pid}|paid|pay_{lid}".encode(), pp.hashlib.sha256).hexdigest()
    out = a.post(f"{a.b}/payments/{pid}/confirm", json={
        "razorpay_payment_id": f"pay_{lid}", "razorpay_payment_link_id": lid,
        "razorpay_payment_link_reference_id": pid, "razorpay_payment_link_status": "paid",
        "razorpay_signature": sig}).json()
    assert out["status"] == "paid", out
    return pid


def _credits(org_id: str) -> list[WalletTransaction]:
    from app.models.billing import Wallet

    with SessionLocal() as db:
        return list(db.scalars(select(WalletTransaction).join(Wallet, Wallet.id == WalletTransaction.wallet_id)
                               .where(Wallet.organization_id == org_id, WalletTransaction.type == "referral_credit")))


def _reward(days: int = 15) -> dict:
    with SessionLocal() as db:
        return referrals.reward_due(db, utcnow() + timedelta(days=days))


def _referral(org_id: str) -> Referral | None:
    with SessionLocal() as db:
        return db.scalar(select(Referral).where(Referral.referred_organization_id == org_id))


def test_a_referred_business_tops_up_and_both_get_credit_after_the_hold(rzp):  # noqa: F811
    ref = _india("ravi@example.com", "Ravi Kumar", "Kumar Digital")
    page = ref.get(f"/organizations/{ref.org['id']}/referrals").json()
    code = page["code"]
    assert page["enabled"] and page["link"].endswith(f"/?ref={code}") and page["stats"]["signed_up"] == 0
    assert page["terms"] == {"reward": 500.0, "friend_reward": 250.0, "min_topup": 1000.0, "currency": "INR",
                             "hold_days": 14, "max_per_month": 20, "qualify_days": 90}
    assert ref.get(f"/organizations/{ref.org['id']}/referrals").json()["code"] == code  # stable
    pub = Api().get(f"/public/referrals/{code.lower()}").json()
    assert pub == {"valid": True, "referrer": "Kumar Digital", "friend_reward_inr": 250.0, "min_topup_inr": 1000.0}
    assert Api().get("/public/referrals/NOPE1234").json() == {"valid": False}

    friend = _india("sita@example.com", "Sita Rao", "Sharma Dental Clinic", ref=code)
    assert _referral(friend.org["id"]).status == "pending"
    rows = ref.get(f"/organizations/{ref.org['id']}/referrals").json()["referrals"]
    assert [(r["business"], r["status"]) for r in rows] == [("Sh••• De••• Cl•••", "pending")]

    _pay(friend, rzp, "500")  # below the minimum: still pending
    assert _referral(friend.org["id"]).status == "pending"
    pid = _pay(friend, rzp, "1000")
    r = _referral(friend.org["id"])
    assert r.status == "qualified" and r.qualifying_payment_id == pid
    assert abs((r.reward_at - r.qualified_at) - timedelta(days=14)) < timedelta(seconds=5)

    assert _reward(days=0) == {"rewarded": 0, "voided": 0, "waiting": 0}  # still in the hold
    assert _reward() == {"rewarded": 1, "voided": 0, "waiting": 0}
    assert _reward() == {"rewarded": 0, "voided": 0, "waiting": 0}  # once only
    (a,), (b,) = _credits(ref.org["id"]), _credits(friend.org["id"])
    assert (Decimal(str(a.amount)), Decimal(str(b.amount))) == (Decimal("500.00"), Decimal("250.00"))
    assert "referral_credit" in refunds.NON_REFUNDABLE_TYPES

    page = ref.get(f"/organizations/{ref.org['id']}/referrals").json()
    assert page["stats"] == {"signed_up": 1, "qualified": 0, "rewarded": 1, "earned": 500.0}
    mine = friend.get(f"/organizations/{friend.org['id']}/referrals").json()["invited_by"]
    assert mine["referrer"] == "Kumar Digital" and mine["status"] == "rewarded" and mine["reward"] == 250.0
    notes = ref.get("/notifications").json()
    assert any(n["type"] == "referral_rewarded" for n in notes.get("items", notes))

    # Refunding the qualifying top-up later takes both credits back (refunds.create calls this).
    from app.models.billing import Wallet

    with SessionLocal() as db:
        referrals.reverse_for_refund(db, db.get(Payment, pid), None)
        referrals.reverse_for_refund(db, db.get(Payment, pid), None)  # once only
        db.commit()
        w = db.scalar(select(Wallet).where(Wallet.organization_id == friend.org["id"]))
        assert refunds.non_refundable_credit(db, w) == Decimal(0) or "trial_credit" in {
            t.type for t in db.scalars(select(WalletTransaction).where(WalletTransaction.wallet_id == w.id))}
    assert sum(Decimal(str(t.amount)) for t in _credits(ref.org["id"])) == 0
    assert sum(Decimal(str(t.amount)) for t in _credits(friend.org["id"])) == 0
    assert _referral(friend.org["id"]).status == "void"


def test_a_refunded_top_up_voids_the_referral_and_the_monthly_cap_waits(rzp, monkeypatch):  # noqa: F811
    ref = _india("ravi@example.com", "Ravi Kumar", "Kumar Digital")
    code = ref.get(f"/organizations/{ref.org['id']}/referrals").json()["code"]
    f1 = _india("one@example.com", "One", "First Shop", ref=code)
    f2 = _india("two@example.com", "Two", "Second Shop", ref=code)
    f3 = _india("three@example.com", "Three", "Third Shop", ref=code)
    p1 = _pay(f1, rzp, "1000")
    _pay(f2, rzp, "1000")
    _pay(f3, rzp, "1000")
    with SessionLocal() as db:  # a refund of the first top-up is under way
        db.add(PaymentRefund(organization_id=f1.org["id"], payment_id=p1, provider="razorpay",
                             provider_refund_ref="rf1", amount=1180, wallet_amount=1000, currency="INR",
                             status="pending", reason="Customer asked"))
        db.commit()
    monkeypatch.setattr(settings, "REFERRAL_MAX_PER_MONTH", 1)
    assert _reward() == {"rewarded": 1, "voided": 1, "waiting": 1}
    r1 = _referral(f1.org["id"])
    assert r1.status == "void" and r1.void_reason == "The qualifying top-up didn't go through" and not _credits(f1.org["id"])
    assert len(_credits(ref.org["id"])) == 1
    monkeypatch.setattr(settings, "REFERRAL_MAX_PER_MONTH", 2)
    assert _reward()["rewarded"] == 1 and len(_credits(ref.org["id"])) == 2


@pytest.mark.parametrize("case", ["member", "second_org", "old_account", "unknown", "disabled"])
def test_referrals_that_do_not_count(rzp, monkeypatch, case):  # noqa: F811
    ref = _india("ravi@example.com", "Ravi Kumar", "Kumar Digital")
    ref.org_id = ref.org["id"]
    code = ref.get(f"/organizations/{ref.org_id}/referrals").json()["code"]
    if case == "member":  # someone already in the referring business: a self-referral
        ref.org = {"id": ref.org_id}
        user = invite_and_join(ref, "staff@example.com", "admin")
    else:
        user = Api().register("new@example.com", "New Person")
    if case == "second_org":
        user.create_org("My First Business")
    if case == "old_account":
        from app.models.user import User

        with SessionLocal() as db:
            u = db.get(User, user.user["id"])
            u.created_at = utcnow() - timedelta(days=31)
            db.commit()
    if case == "unknown":
        code = "ZZZZ9999"
    if case == "disabled":
        monkeypatch.setattr(settings, "REFERRALS_ENABLED", False)
        assert Api().get(f"/public/referrals/{code}").json() == {"valid": False}
    r = user.post("/organizations", json={"name": "Side Business", "country": "IN", "referral_code": code})
    assert r.status_code == 201, r.text  # the organization is always created
    assert _referral(r.json()["id"]) is None


def test_how_businesses_are_compared():
    assert rc.norm_email("Ravi.Kumar+shop2@GoogleMail.com") == rc.norm_email("ravikumar@gmail.com")
    assert rc.norm_email("ravi+a@acme.in") == "ravi@acme.in" and rc.norm_email("ravi.k@acme.in") == "ravi.k@acme.in"
    assert rc._pan(_gstin("ABCDE1234F", "29")) == rc._pan(_gstin("ABCDE1234F", "27")) == "ABCDE1234F"
    assert rc._network("10.0.0.4") is None and rc._network("127.0.0.1") is None and rc._network("testclient") is None
    assert rc._network("2401:4900:1c2a:5d10::7") == rc._network("2401:4900:1c2a:5d10:ffff::1")
    assert rc._domain("a@gmail.com") is None and rc._domain("a@acme.in") == "acme.in"
    assert rc._site("https://www.Acme.in/about") == "acme.in"
    a, b = rc.Fingerprint(), rc.Fingerprint()
    for f in (a, b):
        f.add("upi", "ravi@okicici")
        f.add("ip", "49.36.10.20")
    out = rc.compare(a, b)
    assert [(s["kind"], s["strength"], s["detail"]) for s in out] == [
        ("upi", "strong", "ra•••@okicici"), ("ip", "weak", "49.36.10.•")]


def test_a_gmail_alias_of_the_referrer_is_not_a_new_business(rzp):  # noqa: F811
    ref = _india("ravi.kumar@gmail.com", "Ravi Kumar", "Kumar Digital")
    code = ref.get(f"/organizations/{ref.org['id']}/referrals").json()["code"]
    alias = _india("ravikumar+shop2@gmail.com", "Ravi K", "Second Shop", ref=code)
    assert _referral(alias.org["id"]) is None


@pytest.mark.parametrize("link", ["tax_id", "upi"])
def test_a_strong_match_ends_the_referral_and_a_super_admin_can_overrule(rzp, root, link):  # noqa: F811
    ref = _india("ravi@example.com", "Ravi Kumar", "Kumar Digital", pan="ZZZZZ9999Z")
    code = ref.get(f"/organizations/{ref.org['id']}/referrals").json()["code"]
    friend = _india("sita@example.com", "Sita Rao", "Rao Traders", ref=code,
                    pan="ZZZZZ9999Z" if link == "tax_id" else None)
    if link == "upi":  # the referrer's own UPI ID pays for both businesses
        _pay(ref, rzp, "500")
    _pay(friend, rzp, "1000")
    if link == "upi":
        with SessionLocal() as db:  # what Razorpay reported for each payment
            for p in db.scalars(select(Payment).where(Payment.status == "paid")):
                p.meta = {**p.meta, "method_label": "UPI", "method_detail": "ravi@okicici", "payer_email": None}
            db.commit()
    assert _reward() == {"rewarded": 0, "voided": 1, "waiting": 0}
    r = _referral(friend.org["id"])
    assert r.status == "void" and r.void_reason == "Linked to the referring business"
    assert r.checks["signals"][0]["kind"] == link and r.checks["signals"][0]["strength"] == "strong"
    assert not _credits(ref.org["id"]) and not _credits(friend.org["id"])
    row = ref.get(f"/organizations/{ref.org['id']}/referrals").json()["referrals"][0]
    assert row["status"] == "void" and row["void_reason"] == "Linked to the referring business"

    # Customers can't see or decide reviews; super admins see the match and may overrule it.
    assert ref.get("/admin/referrals").status_code == 403
    page = root.get("/admin/referrals?status=flagged").json()
    (item,) = page["items"]
    assert item["can_decide"] and item["referrer"]["name"] == "Kumar Digital" and item["signals"][0]["kind"] == link
    assert "ZZZZZ9999Z" not in str(item) and "ravi@okicici" not in str(item)  # masked
    out = root.post(f"/admin/referrals/{item['id']}/approve", json={"note": "Brothers, separate firms"}).json()
    assert out["result"] == "rewarded" and out["status"] == "rewarded" and out["decision"] == "approved"
    assert len(_credits(ref.org["id"])) == 1 and len(_credits(friend.org["id"])) == 1
    assert root.post(f"/admin/referrals/{item['id']}/approve", json={}).json()["error"]["code"] == \
        "REFERRAL_NOT_IN_REVIEW"


def test_a_weak_match_waits_for_review_and_rejecting_ends_it(rzp, root):  # noqa: F811
    shared = "Unit 4, WeWork Enam Sambhav\nBKC"  # a co-working space: two real businesses can share it
    ref = _india("ravi@example.com", "Ravi Kumar", "Kumar Digital", address=shared)
    code = ref.get(f"/organizations/{ref.org['id']}/referrals").json()["code"]
    friend = _india("sita@example.com", "Sita Rao", "Rao Traders", ref=code, address=shared)
    other = _india("amit@example.com", "Amit Shah", "Shah Foods", ref=code)
    _pay(friend, rzp, "1000")
    _pay(other, rzp, "1000")
    assert _reward() == {"rewarded": 1, "voided": 0, "waiting": 0, "review": 1}
    r = _referral(friend.org["id"])
    assert r.status == "review" and [s["kind"] for s in r.checks["signals"]] == ["address"]
    assert _reward() == {"rewarded": 0, "voided": 0, "waiting": 0}  # stays put until someone decides
    mine = friend.get(f"/organizations/{friend.org['id']}/referrals").json()["invited_by"]
    assert mine["status"] == "review"
    stats = ref.get(f"/organizations/{ref.org['id']}/referrals").json()["stats"]
    assert stats["qualified"] == 1 and stats["rewarded"] == 1

    page = root.get("/admin/referrals?status=review").json()
    assert page["total"] == 1 and page["counts"]["review"] == 1
    out = root.post(f"/admin/referrals/{r.id}/reject", json={"note": "Same owner"}).json()
    assert out["status"] == "void" and out["decision"] == "rejected" and out["note"] == "Same owner"
    assert not _credits(friend.org["id"]) and len(_credits(ref.org["id"])) == 1
