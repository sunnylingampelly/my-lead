"""GET /public/company: the business details shown on the Contact us and policy pages."""
from app.core.config import settings
from tests.conftest import Api


def test_public_company_reads_seller_settings(monkeypatch):
    monkeypatch.setattr(settings, "SELLER_LEGAL_NAME", "Acme Technologies")
    monkeypatch.setattr(settings, "SELLER_ADDRESS", "12 MG Road, Bengaluru 560001, Karnataka")
    monkeypatch.setattr(settings, "SELLER_GSTIN", "29ABCDE1234F1Z5")
    monkeypatch.setattr(settings, "GST_REGISTERED", True)
    monkeypatch.setattr(settings, "SUPPORT_PHONE", "+91 98000 00000")
    r = Api().client.get("/api/v1/public/company")
    assert r.status_code == 200
    assert r.json() == {"legal_name": "Acme Technologies", "address": "12 MG Road, Bengaluru 560001, Karnataka",
                        "gstin": "29ABCDE1234F1Z5", "phone": "+91 98000 00000"}


def test_public_company_hides_gstin_and_empty_values(monkeypatch):
    monkeypatch.setattr(settings, "GST_REGISTERED", False)
    monkeypatch.setattr(settings, "SELLER_GSTIN", "29ABCDE1234F1Z5")
    monkeypatch.setattr(settings, "SELLER_ADDRESS", "")
    monkeypatch.setattr(settings, "SUPPORT_PHONE", None)
    body = Api().client.get("/api/v1/public/company").json()
    assert body["gstin"] is None and body["address"] is None and body["phone"] is None
