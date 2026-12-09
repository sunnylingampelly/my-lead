"""Lead form file uploads, drawn signatures and UPI payments."""
import base64
import io

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.integrations.storage import get_storage
from app.models.forms import LeadFormSubmission
from app.services.forms import files
from tests.test_forms import CONTACT, _create, _publish, _submit, _token, _update_draft

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


@pytest.fixture
def fx(owner, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_BACKEND", "local")
    monkeypatch.setattr(settings, "LOCAL_STORAGE_PATH", str(tmp_path))
    a = owner
    a.app_id = a.app["id"]
    a.f = f"/apps/{a.app_id}/forms"
    form = _create(a)

    def add(d):
        d["fields"] += [
            {"id": "cv", "type": "file", "label": "Your CV", "required": True, "max_mb": 1,
             "map_to": {"kind": "standard", "key": "city"}},
            {"id": "sign", "type": "signature", "label": "Sign here", "required": True},
            {"id": "fee", "type": "payment", "label": "Booking fee", "required": True, "upi_id": "acme@okhdfcbank",
             "payee_name": "Acme Dental", "amount": 499, "payment_note": "Booking fee"},
        ]

    _update_draft(a, form, add)
    a.form = _publish(a, form)
    return a


def _upload(a, name="cv.pdf", data=PDF, field="cv", token=None):
    return a.client.post(f"/api/v1/public/forms/{a.form['public_id']}/upload",
                         data={"field": field, "render_token": token if token is not None else _token(a.form["public_id"])},
                         files={"file": (name, io.BytesIO(data), "application/octet-stream")})


def _sig() -> str:
    return "data:image/png;base64," + base64.b64encode(PNG).decode()


def test_upload_checks_type_size_and_token(fx):
    r = _upload(fx)
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "cv.pdf" and r.json()["token"]
    bad = _upload(fx, name="cv.html", data=b"<script>")
    assert bad.status_code == 422 and "isn't accepted" in bad.json()["error"]["message"]
    fake = _upload(fx, name="cv.pdf", data=b"MZ\x90\x00 not a pdf")
    assert fake.status_code == 422 and "doesn't match" in fake.json()["error"]["message"]
    big = _upload(fx, data=PDF + b"0" * (1024 * 1024))
    assert big.status_code == 422 and "1 MB" in big.json()["error"]["message"]
    assert _upload(fx, token="forged").json()["error"]["code"] == "INVALID_TOKEN"
    assert _upload(fx, field="email").json()["error"]["code"] == "INVALID_FIELD"


def test_submit_with_file_signature_and_payment(fx):
    tok = _upload(fx).json()["token"]
    vals = {**CONTACT, "cv": tok, "sign": _sig(), "fee": {"reference": "4123 5678 9012"}}
    r = _submit(fx, fx.form, vals)
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        sub = db.scalar(select(LeadFormSubmission).where(LeadFormSubmission.form_id == fx.form["id"]))
        v = sub.values
    assert v["cv"]["name"] == "cv.pdf" and v["cv"]["type"] == "application/pdf"
    assert get_storage().get(v["cv"]["key"]) == PDF
    assert v["sign"]["type"] == "image/png" and v["sign"]["signed_at"] and get_storage().get(v["sign"]["key"]) == PNG
    assert v["fee"] == {"amount": 499.0, "currency": "INR", "reference": "412356789012", "upi_id": "acme@okhdfcbank",
                        "status": "unverified"}
    # The file is not mapped onto the contact even though the draft asked for it.
    contact = fx.get(f"/apps/{fx.app_id}/contacts/{sub.contact_id}").json()
    assert contact.get("city") in (None, "")

    # The team downloads files as attachments; other apps can't.
    url = f"{fx.f}/{fx.form['id']}/submissions/{sub.id}/files/cv"
    d = fx.get(url)
    assert d.status_code == 200 and d.content == PDF
    assert d.headers["content-disposition"].startswith("attachment;") and d.headers["x-content-type-options"] == "nosniff"
    assert fx.get(f"{fx.f}/{fx.form['id']}/submissions/{sub.id}/files/fee").status_code == 404
    listed = fx.get(f"{fx.f}/{fx.form['id']}/submissions").json()["items"][0]
    assert listed["values"]["fee"]["reference"] == "412356789012"
    csv_text = fx.get(f"{fx.f}/{fx.form['id']}/submissions/export").text
    assert "cv.pdf" in csv_text and "412356789012" in csv_text

    # Deleting the submission removes its files.
    assert fx.delete(f"{fx.f}/{fx.form['id']}/submissions/{sub.id}").status_code == 204
    with pytest.raises(OSError):
        get_storage().get(v["cv"]["key"])


def test_invalid_file_signature_and_payment_values(fx):
    other = _create(fx, name="Other")
    vals = {**CONTACT, "cv": "not-a-token", "sign": "data:image/jpeg;base64,AAAA", "fee": {"reference": "x"}}
    r = _submit(fx, fx.form, vals)
    errs = r.json()["error"]["details"]["fields"]
    assert set(errs) >= {"cv", "sign", "fee"} and "Upload the file again" in errs["cv"]
    missing = _submit(fx, fx.form, {**CONTACT, "sign": _sig()}, client_id="client-0002")
    assert "cv" in missing.json()["error"]["details"]["fields"] and "fee" in missing.json()["error"]["details"]["fields"]
    # A token from another form is refused.
    stolen = files._sign({"f": other["id"], "fid": "cv", "k": "x/y/z.pdf", "n": "a.pdf", "s": 1, "t": "application/pdf",
                          "at": 9_999_999_999})
    r = _submit(fx, fx.form, {**CONTACT, "cv": stolen, "sign": _sig(), "fee": {"reference": "412356789012"}},
                client_id="client-0003")
    assert "cv" in r.json()["error"]["details"]["fields"]


def test_payment_field_needs_upi_id_and_renders_qr(fx):
    form = _create(fx, name="Pay")

    def add(d):
        d["fields"].append({"id": "fee", "type": "payment", "label": "Fee"})

    _update_draft(fx, form, add)
    r = fx.post(f"{fx.f}/{form['id']}/publish")
    assert r.status_code == 422 and r.json()["error"]["code"] == "UPI_ID_REQUIRED"
    bad = fx.get(f"{fx.f}/{form['id']}").json()["draft"]
    bad["fields"][-1]["upi_id"] = "not a vpa"
    assert fx.patch(f"{fx.f}/{form['id']}", json={"draft": bad}).status_code == 422
    page = fx.client.get(f"/embed/f/{fx.form['public_id']}").text
    assert "<svg" in page and "upi://pay?pa=acme@okhdfcbank" in page and "am=499.00" in page and "cu=INR" in page
    assert 'type="file"' in page and 'id="s_sign"' in page
    assert files.upi_link({"upi_id": "a@b", "payee_name": "A & B"}).startswith("upi://pay?pa=a@b&pn=A%20%26%20B&cu=INR")
