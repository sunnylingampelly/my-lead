"""Quotations and UPI payment requests from deals: settings validation, numbering, totals with GST split, the send
flow, the public quote page (view, PDF, accept, decline, expiry), payment requests (claim, confirm, reject, cancel),
CRM activity and events, permissions and isolation."""
from datetime import date, timedelta

from sqlalchemy import select, update

from app.core.database import SessionLocal
from app.models import CrmActivity, CrmEvent, Notification
from app.models.quotes import Quote
from tests.conftest import Api, invite_and_join
from tests.test_crm import _contact, crm  # noqa: F401 - `crm` is a fixture

SETTINGS = {"business_name": "Acme Solar", "address": "12 MG Road, Bengaluru", "gstin": "27AAPFU0939F1ZV",
            "upi_id": "acmesolar@okhdfcbank", "payee_name": "Acme Solar", "terms": "50% advance.",
            "validity_days": 10}
ITEMS = [{"name": "Solar panel 540W", "quantity": 10, "unit": "pcs", "unit_price": 12000, "tax_pct": 12,
          "hsn": "8541"},
         {"name": "Installation", "quantity": 1, "unit_price": 20000, "discount_pct": 10, "tax_pct": 18}]


def _deal(a, company_gstin: str | None = None) -> dict:
    c = _contact(a, "Ravi", phone="+919812345678")
    body = {"title": "Rooftop solar 5kW", "amount": 150000, "contact_id": c["id"]}
    if company_gstin:
        co = a.post(f"{a.c}/companies", json={"name": "Ravi Traders", "gstin": company_gstin})
        assert co.status_code == 201, co.text
        body["company_id"] = co.json()["id"]
    r = a.post(f"{a.c}/deals", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _public(path: str, **kw):
    return Api().client.request(kw.pop("method", "GET"), f"/api/v1/public/{path}", follow_redirects=False, **kw)


def test_settings_validation(crm):  # noqa: F811
    a = crm
    assert a.patch(f"{a.c}/quote-settings", json={"gstin": "27AAPFU0939F1ZX"}).status_code == 422
    assert a.patch(f"{a.c}/quote-settings", json={"upi_id": "not-a-vpa"}).status_code == 422
    assert a.patch(f"{a.c}/quote-settings", json={"prefix": "Q 1"}).status_code == 422
    r = a.patch(f"{a.c}/quote-settings", json=SETTINGS)
    assert r.status_code == 200 and r.json()["gstin"] == "27AAPFU0939F1ZV"
    viewer = invite_and_join(a, "viewer@example.com", "viewer", [a.app_id])
    assert viewer.get(f"{a.c}/quote-settings").status_code == 200
    assert viewer.patch(f"{a.c}/quote-settings", json={"terms": "x"}).status_code == 403


def test_quote_totals_send_accept_and_pay(crm):  # noqa: F811
    a = crm
    a.patch(f"{a.c}/quote-settings", json=SETTINGS)
    d = _deal(a, company_gstin="27AAPFU0939F1ZV")  # same state as the seller: CGST + SGST
    assert a.post(f"{a.c}/deals/{d['id']}/quotes", json={"items": []}).status_code == 422
    r = a.post(f"{a.c}/deals/{d['id']}/quotes", json={"items": ITEMS})
    assert r.status_code == 201, r.text
    q = r.json()
    year = date.today().year
    assert q["number"] == f"Q-{year}-0001" and q["status"] == "draft" and q["buyer"]["gstin"] == "27AAPFU0939F1ZV"
    # 10 x 12,000 = 1,20,000 @12% = 14,400; 20,000 - 10% = 18,000 @18% = 3,240
    assert q["subtotal"] == 140000 and q["discount_total"] == 2000 and q["tax_total"] == 17640
    assert q["total"] == 155640
    assert [t["label"] for t in q["tax_lines"]] == ["CGST @ 6%", "SGST @ 6%", "CGST @ 9%", "SGST @ 9%"]
    q2 = a.post(f"{a.c}/deals/{d['id']}/quotes", json={"items": ITEMS[:1], "title": "Panels only"}).json()
    assert q2["number"] == f"Q-{year}-0002"
    assert a.delete(f"{a.c}/quotes/{q2['id']}").status_code == 204

    # Draft: no public page.
    token = q["public_url"].rsplit("/", 1)[1]
    assert _public(f"quotes/{token}").status_code == 404
    r = a.post(f"{a.c}/quotes/{q['id']}/send")
    assert r.status_code == 200, r.text
    assert r.json()["quote"]["status"] == "sent" and q["public_url"] in r.json()["email"]["body"]
    assert a.delete(f"{a.c}/quotes/{q['id']}").status_code == 409  # sent quotes stay

    page = _public(f"quotes/{token}")
    assert page.status_code == 200 and "Solar panel 540W" in page.text and "Accept quote" in page.text
    assert "Content-Security-Policy" in page.headers
    pdf = _public(f"quotes/{token}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    staff_pdf = a.get(f"{a.c}/quotes/{q['id']}/pdf")
    assert staff_pdf.status_code == 200 and staff_pdf.content.startswith(b"%PDF")
    assert a.get(f"{a.c}/quotes/{q['id']}").json()["viewed_at"]

    r = _public(f"quotes/{token}/accept", method="POST", data={"name": ""})
    assert r.status_code == 303 and r.headers["location"].endswith("?error=name")
    r = _public(f"quotes/{token}/accept", method="POST", data={"name": "Ravi Kumar"})
    assert r.status_code == 303
    q = a.get(f"{a.c}/quotes/{q['id']}").json()
    assert q["status"] == "accepted" and q["accepted_by"] == "Ravi Kumar" and q["payment_request_id"]
    assert _public(f"quotes/{token}/decline", method="POST", data={}).headers["location"].endswith("?error=closed")
    assert a.patch(f"{a.c}/quotes/{q['id']}", json={"notes": "x"}).status_code == 409
    with SessionLocal() as db:
        assert db.scalar(select(CrmEvent).where(CrmEvent.kind == "quote_accepted", CrmEvent.deal_id == d["id"]))
        subjects = list(db.scalars(select(CrmActivity.subject).where(CrmActivity.deal_id == d["id"])))
        assert any("accepted by Ravi Kumar" in s for s in subjects)
        assert db.scalar(select(Notification).where(Notification.type == "quote_accepted"))
    # The accepted quote moved the deal to its last open stage, with the quote's total as the amount.
    deal = a.get(f"{a.c}/deals/{d['id']}").json()
    assert deal["status"] == "open" and float(deal["amount"]) == 155640
    stages = [s for s in a.get(f"{a.c}/pipelines").json()[0]["stages"] if s["kind"] == "open"]
    assert deal["stage_id"] == stages[-1]["id"]

    # Pay the payment request created on acceptance.
    listing = a.get(f"{a.c}/deals/{d['id']}/quotes").json()
    pr = listing["payment_requests"][0]
    assert pr["amount"] == 155640 and pr["status"] == "pending"
    ptoken = pr["url"].rsplit("/", 1)[1]
    page = _public(f"pay-requests/{ptoken}")
    assert page.status_code == 200 and "upi://pay?pa=acmesolar@okhdfcbank" in page.text and "<svg" in page.text
    assert _public(f"pay-requests/{ptoken}", method="POST", data={"reference": "12"}).status_code == 422
    r = _public(f"pay-requests/{ptoken}", method="POST", data={"reference": "4123 5678 9012", "name": "Ravi"})
    assert r.status_code == 200 and "Being checked" in r.text
    # The "being checked" page reloads itself, so the buyer sees "Paid" once the team confirms.
    assert 'http-equiv="refresh"' in _public(f"pay-requests/{ptoken}").text
    assert a.post(f"{a.c}/payment-requests/{pr['id']}/reject").json()["status"] == "pending"
    _public(f"pay-requests/{ptoken}", method="POST", data={"reference": "412356789012"})
    r = a.post(f"{a.c}/payment-requests/{pr['id']}/confirm")
    assert r.status_code == 200 and r.json()["status"] == "paid" and r.json()["reference"] == "412356789012"
    # Paid in full: the deal is won.
    assert a.get(f"{a.c}/deals/{d['id']}").json()["status"] == "won"
    assert "Payment received" in _public(f"pay-requests/{ptoken}").text
    assert a.post(f"{a.c}/payment-requests/{pr['id']}/cancel").status_code == 409


def test_revisions_decline_expiry_and_standalone_payment_link(crm):  # noqa: F811
    a = crm
    d = _deal(a)
    # No UPI ID yet: payment links are refused.
    assert a.post(f"{a.c}/deals/{d['id']}/payment-requests", json={"amount": 5000}).status_code == 422
    a.patch(f"{a.c}/quote-settings", json={"business_name": "Acme", "upi_id": "acme@okicici"})
    q = a.post(f"{a.c}/deals/{d['id']}/quotes", json={"items": [{"name": "Audit", "unit_price": 5000,
                                                                  "tax_pct": 18}]}).json()
    assert [t["label"] for t in q["tax_lines"]] == ["Tax @ 18%"]  # seller without GSTIN
    a.post(f"{a.c}/quotes/{q['id']}/send")
    r = a.patch(f"{a.c}/quotes/{q['id']}", json={"items": [{"name": "Audit", "unit_price": 6000}]})
    assert r.json()["status"] == "draft" and r.json()["revision"] == 2 and r.json()["total"] == 6000
    a.post(f"{a.c}/quotes/{q['id']}/send")
    token = q["public_url"].rsplit("/", 1)[1]
    _public(f"quotes/{token}/decline", method="POST", data={"reason": "Too expensive"})
    q = a.get(f"{a.c}/quotes/{q['id']}").json()
    assert q["status"] == "declined" and q["decline_reason"] == "Too expensive"
    copy = a.post(f"{a.c}/quotes/{q['id']}/duplicate").json()
    assert copy["status"] == "draft" and copy["number"] != q["number"] and copy["total"] == 6000
    a.post(f"{a.c}/quotes/{copy['id']}/send")
    with SessionLocal() as db:
        db.execute(update(Quote).where(Quote.id == copy["id"]).values(valid_until=date.today() - timedelta(days=2)))
        db.commit()
    assert a.get(f"{a.c}/quotes/{copy['id']}").json()["status"] == "expired"
    ctoken = copy["public_url"].rsplit("/", 1)[1]
    assert "expired" in _public(f"quotes/{ctoken}").text
    assert _public(f"quotes/{ctoken}/accept", method="POST", data={"name": "X"}).headers["location"].endswith(
        "?error=closed")

    r = a.post(f"{a.c}/deals/{d['id']}/payment-requests", json={"amount": 2500.5, "note": "Advance"})
    assert r.status_code == 201 and r.json()["amount"] == 2500.5
    assert a.post(f"{a.c}/payment-requests/{r.json()['id']}/cancel").json()["status"] == "cancelled"
    assert "no longer active" in _public(f"pay-requests/{r.json()['url'].rsplit('/', 1)[1]}").text
    # Paid straight to the UPI ID without entering a reference: the team marks it paid once it's in the bank.
    r = a.post(f"{a.c}/deals/{d['id']}/payment-requests", json={"amount": 1000, "note": "Balance"})
    c = a.post(f"{a.c}/payment-requests/{r.json()['id']}/confirm")
    assert c.status_code == 200 and c.json()["status"] == "paid" and c.json()["reference"] is None
    assert "Payment received" in _public(f"pay-requests/{r.json()['url'].rsplit('/', 1)[1]}").text
    assert _public("pay-requests/nope").status_code == 404 and _public("quotes/nope").status_code == 404


def test_permissions_and_isolation(crm):  # noqa: F811
    a = crm
    d = _deal(a)
    q = a.post(f"{a.c}/deals/{d['id']}/quotes", json={"items": ITEMS}).json()
    viewer = invite_and_join(a, "viewer@example.com", "viewer", [a.app_id])
    assert viewer.get(f"{a.c}/quotes/{q['id']}").status_code == 200
    assert viewer.post(f"{a.c}/deals/{d['id']}/quotes", json={"items": ITEMS}).status_code == 403
    assert viewer.post(f"{a.c}/quotes/{q['id']}/send").status_code == 403
    other = Api().register("other@example.com", "Other")
    org = other.create_org("Other Org")
    app = other.create_app(org["id"], "Theirs")
    assert other.get(f"/apps/{app['id']}/crm/quotes/{q['id']}").status_code == 404
    assert other.post(f"/apps/{app['id']}/crm/deals/{d['id']}/quotes", json={"items": ITEMS}).status_code == 404
