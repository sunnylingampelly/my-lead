"""What buyers see: the quote PDF and the public quote and payment pages (plain HTML served by the API, no login)."""
from html import escape as e

from app.models.quotes import PaymentRequest, Quote
from app.services.billing.invoices import _finish, _latin, _pdf, fmt_amount
from app.services.crm import quotes as svc
from app.utils.time import utcnow


def _money(x, cur: str) -> str:
    return fmt_amount(x, cur)


# ------------------------------------------------------------------ PDF

def render_pdf(q: Quote) -> bytes:
    pdf = _pdf()
    w = pdf.epw
    s, b, cur = q.seller or {}, q.buyer or {}, q.currency
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(w, 9, "QUOTATION", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    meta = f"No. {q.number}" + (f" (revision {q.revision})" if q.revision > 1 else "")
    meta += f"    Date: {(q.sent_at or q.created_at):%d %b %Y}"
    if q.valid_until:
        meta += f"    Valid until: {q.valid_until:%d %b %Y}"
    pdf.cell(w, 5, _latin(meta), align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)

    def lines(label: str, d: dict, name_keys: tuple) -> list[str]:
        out = [label] + [d.get(k) for k in name_keys if d.get(k)]
        out += [ln for ln in (d.get("address") or "").splitlines() if ln.strip()]
        out += [f"GSTIN: {d['gstin']}"] if d.get("gstin") else []
        out += [x for x in (d.get("email"), d.get("phone")) if x]
        return out

    col = (w - 6) / 2
    top = pdf.get_y()
    bottoms = []
    for idx, ls in enumerate((lines("From", s, ("name",)), lines("To", b, ("company", "name")))):
        pdf.set_xy(pdf.l_margin + idx * (col + 6), top)
        for n, ln in enumerate(ls):
            pdf.set_font("Helvetica", "B" if n < 2 else "", 8 if n == 0 else 9)
            pdf.set_x(pdf.l_margin + idx * (col + 6))
            pdf.multi_cell(col, 4.6, _latin(ln), new_x="LMARGIN", new_y="NEXT")
        bottoms.append(pdf.get_y())
    pdf.set_y(max(bottoms) + 4)
    pdf.set_font("Helvetica", "B", 11)
    pdf.multi_cell(w, 6, _latin(q.title), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1)

    items, _ = svc.compute(q.items or [])
    cols = (("Item", w * 0.40, "L"), ("Qty", w * 0.09, "R"), ("Rate", w * 0.15, "R"), ("Disc.", w * 0.08, "R"),
            ("Tax", w * 0.08, "R"), ("Amount", w * 0.20, "R"))
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_fill_color(240, 240, 240)
    for txt, cw, al in cols:
        pdf.cell(cw, 7, txt, border=1, align=al, fill=True)
    pdf.ln()
    pdf.set_font("Helvetica", "", 9)
    for it in items:
        name = it["name"] + (f" (HSN/SAC {it['hsn']})" if it.get("hsn") else "")
        if it.get("description"):
            name += f"\n{it['description']}"
        qty = f"{it['quantity']:g}" + (f" {it['unit']}" if it.get("unit") else "")
        vals = (name, qty, _money(it["unit_price"], cur).split(" ", 1)[1],
                f"{it.get('discount_pct') or 0:g}%", f"{it.get('tax_pct') or 0:g}%",
                _money(it["amount"], cur).split(" ", 1)[1])
        # The item cell wraps: measure its height first so the row's other cells match it.
        hh = 5 * max(1, len(pdf.multi_cell(cols[0][1], 5, _latin(vals[0]), dry_run=True, output="LINES")))
        if pdf.get_y() + hh > pdf.page_break_trigger:
            pdf.add_page()
        y0 = pdf.get_y()
        pdf.multi_cell(cols[0][1], 5, _latin(vals[0]), border=1, new_x="RIGHT", new_y="TOP", max_line_height=5)
        pdf.set_xy(pdf.l_margin + cols[0][1], y0)
        for (_, cw, al), v in zip(cols[1:], vals[1:], strict=True):
            pdf.cell(cw, hh, _latin(v), border=1, align=al)
        pdf.set_xy(pdf.l_margin, y0 + hh)

    rows: list[tuple[str, object]] = [("Subtotal", q.subtotal)]
    if q.discount_total:
        rows.append(("Discount", -svc._d(q.discount_total)))
    rows += [(lbl, a) for lbl, a in svc.tax_lines(q)]
    rows.append((f"Total ({cur})", q.total))
    label_w = sum(c[1] for c in cols[:-1])
    for n, (label, val) in enumerate(rows):
        last = n == len(rows) - 1
        pdf.set_font("Helvetica", "B" if last else "", 9)
        pdf.cell(label_w, 6.5, _latin(label), border=1, align="R")
        pdf.cell(cols[-1][1], 6.5, _money(val, cur), border=1, align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    for head, body in (("Notes", q.notes), ("Terms and conditions", q.terms)):
        if body:
            pdf.set_font("Helvetica", "B", 9)
            pdf.cell(w, 5, head, new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("Helvetica", "", 9)
            pdf.multi_cell(w, 4.6, _latin(body), new_x="LMARGIN", new_y="NEXT")
            pdf.ln(2)
    if q.accepted_at:
        pdf.set_font("Helvetica", "B", 9)
        pdf.multi_cell(w, 5, _latin(f"Accepted online by {q.accepted_by} on {q.accepted_at:%d %b %Y, %H:%M} UTC."),
                       new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 7)
    pdf.set_text_color(120, 120, 120)
    pdf.cell(w, 5, "This is a quotation, not a tax invoice.", new_x="LMARGIN", new_y="NEXT")
    return _finish(pdf, q.sent_at or q.created_at or utcnow(), f"Quotation {q.number}")


def pdf_filename(q: Quote) -> str:
    return f"quotation-{q.number.replace('/', '-')}.pdf"


# ------------------------------------------------------------------ HTML

CSS = """body{font-family:system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;background:#f8fafc;color:#0f172a;
margin:0;line-height:1.5}main{max-width:760px;margin:32px auto;padding:0 16px}.card{background:#fff;border:1px solid
#e2e8f0;border-radius:14px;padding:24px;margin-bottom:16px}h1{font-size:22px;margin:0 0 4px}.muted{color:#64748b;
font-size:14px}table{width:100%;border-collapse:collapse;font-size:14px;margin-top:12px}th,td{padding:8px 6px;
border-bottom:1px solid #e2e8f0;text-align:right;vertical-align:top}th:first-child,td:first-child{text-align:left}
th{color:#64748b;font-weight:600;font-size:12px}tr.total td{font-weight:700;font-size:16px;border-bottom:0}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px;font-size:14px}.badge{display:inline-block;padding:2px
10px;border-radius:999px;font-size:12px;font-weight:600;background:#eef2ff;color:#4338ca}.ok{background:#dcfce7;
color:#166534}.bad{background:#fee2e2;color:#991b1b}input,textarea{font:inherit;padding:9px 11px;border:1px solid
#cbd5e1;border-radius:8px;width:100%;box-sizing:border-box}button,.btn{font:inherit;font-weight:600;padding:10px
18px;border-radius:9px;border:1px solid #4f46e5;background:#4f46e5;color:#fff;cursor:pointer;text-decoration:none;
display:inline-block}.ghost{background:#fff;color:#334155;border-color:#cbd5e1}.row{display:flex;gap:10px;
flex-wrap:wrap;align-items:center;margin-top:12px}pre{white-space:pre-wrap;font:inherit;margin:4px 0 0}
.qr svg{width:180px;height:180px}.err{color:#b91c1c;font-size:14px}@media(max-width:560px){.grid{grid-template-columns:1fr}}"""


def page(title: str, body: str, refresh: int | None = None) -> str:
    again = f'<meta http-equiv="refresh" content="{int(refresh)}">' if refresh else ""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">{again}'
            f"<title>{e(title)}</title><style>{CSS}</style></head><body><main>{body}</main></body></html>")


def not_found() -> str:
    return page("Link not found", '<div class="card"><h1>Link not found</h1><p class="muted">This link is not valid. '
                                  "Ask the business to send it again.</p></div>")


def _party(label: str, d: dict, keys: tuple) -> str:
    rows = [e(d[k]) for k in keys if d.get(k)] + [e(x) for x in (d.get("address"),) if x]
    rows += [f"GSTIN {e(d['gstin'])}"] if d.get("gstin") else []
    return f'<div><div class="muted">{label}</div><strong>{"<br>".join(rows) or "&nbsp;"}</strong></div>'


def quote_page(q: Quote, pr: PaymentRequest | None, error: str | None = None) -> str:
    cur = q.currency
    status = svc.effective_status(q)
    badge = {"sent": ("Awaiting your answer", ""), "accepted": ("Accepted", "ok"), "declined": ("Declined", "bad"),
             "expired": ("Expired", "bad"), "draft": ("Being updated", "")}[status]
    items, _ = svc.compute(q.items or [])
    rows = "".join(
        f"<tr><td>{e(it['name'])}{'<div class=muted>' + e(it['description']) + '</div>' if it.get('description') else ''}"
        f"</td><td>{it['quantity']:g}{(' ' + e(it['unit'])) if it.get('unit') else ''}</td>"
        f"<td>{e(_money(it['unit_price'], cur))}</td><td>{it.get('discount_pct') or 0:g}%</td>"
        f"<td>{it.get('tax_pct') or 0:g}%</td><td>{e(_money(it['amount'], cur))}</td></tr>" for it in items)
    totals = [("Subtotal", q.subtotal)] + ([("Discount", -svc._d(q.discount_total))] if q.discount_total else [])
    totals += svc.tax_lines(q)
    trows = "".join(f'<tr><td colspan="5">{e(lbl)}</td><td>{e(_money(v, cur))}</td></tr>' for lbl, v in totals)
    trows += f'<tr class="total"><td colspan="5">Total</td><td>{e(_money(q.total, cur))}</td></tr>'
    extra = "".join(f'<div class="card"><strong>{h}</strong><pre>{e(t)}</pre></div>'
                    for h, t in (("Notes", q.notes), ("Terms and conditions", q.terms)) if t)
    valid = f" · valid until {q.valid_until:%d %b %Y}" if q.valid_until else ""
    actions = ""
    err = f'<p class="err">{e(error)}</p>' if error else ""
    if status == "sent":
        actions = (f'<div class="card" id="answer"><strong>Accept this quote</strong>{err}<form method="post" '
                   f'action="{e(q.token)}/accept"><div class="row"><input name="name" maxlength="120" required '
                   'placeholder="Type your full name" aria-label="Your full name" style="flex:1;min-width:200px">'
                   '<button type="submit">Accept quote</button></div></form>'
                   f'<details style="margin-top:14px"><summary class="muted">Decline</summary><form method="post" '
                   f'action="{e(q.token)}/decline"><textarea name="reason" rows="2" maxlength="500" '
                   'placeholder="Optional: tell us why" aria-label="Reason"></textarea><div class="row">'
                   '<button class="ghost" type="submit">Decline quote</button></div></form></details></div>')
    elif status == "accepted":
        pay = (f'<div class="row"><a class="btn" href="../pay-requests/{e(pr.token)}">Pay '
               f'{e(_money(pr.amount, pr.currency))} by UPI</a></div>' if pr and pr.status in ("pending", "claimed")
               else "")
        actions = (f'<div class="card"><strong>Accepted by {e(q.accepted_by or "")} on '
                   f'{q.accepted_at:%d %b %Y}.</strong> Thank you!{pay}</div>')
    elif status == "declined":
        actions = '<div class="card">You declined this quote. Contact us if you change your mind.</div>'
    elif status == "expired":
        actions = '<div class="card">This quote has expired. Contact us for an updated one.</div>'
    return page(f"Quotation {q.number}", f"""
<div class="card"><span class="badge {badge[1]}">{badge[0]}</span>
<h1 style="margin-top:10px">{e(q.title)}</h1>
<div class="muted">Quotation {e(q.number)}{f' (revision {q.revision})' if q.revision > 1 else ''}{valid}</div>
<div class="grid" style="margin-top:18px">{_party("From", q.seller or {}, ("name",))}
{_party("To", q.buyer or {}, ("company", "name"))}</div>
<table><thead><tr><th>Item</th><th>Qty</th><th>Rate</th><th>Disc.</th><th>Tax</th><th>Amount</th></tr></thead>
<tbody>{rows}{trows}</tbody></table>
<div class="row"><a class="btn ghost" href="{e(q.token)}/pdf">Download PDF</a></div></div>
{actions}{extra}""")


def payment_page(p: PaymentRequest, done: bool = False, error: str | None = None) -> str:
    from app.services.forms.files import upi_qr_svg

    amt = _money(p.amount, p.currency).replace("INR ", "₹")
    head = (f'<div class="card"><div class="muted">Payment to {e(p.payee_name or p.upi_id)}</div>'
            f'<h1>{e(amt)}</h1>{"<div class=muted>" + e(p.note) + "</div>" if p.note else ""}</div>')
    if p.status == "paid":
        return page("Paid", head + '<div class="card"><span class="badge ok">Paid</span> Payment received. '
                                   "Thank you!</div>")
    if p.status == "cancelled":
        return page("Closed", head + '<div class="card">This payment link is no longer active.</div>')
    if p.status == "claimed" or done:
        # Reloads by itself, so it turns to "Paid" as soon as the business confirms the money reached them.
        return page("Thank you", head + f'<div class="card"><span class="badge">Being checked</span> Thank you. '
                                        f"We'll confirm your payment (reference {e(p.reference or '')}) shortly. "
                                        "This page updates by itself.</div>", refresh=30)
    field = {"upi_id": p.upi_id, "payee_name": p.payee_name or "", "amount": float(p.amount),
             "payment_note": (p.note or "")[:50]}
    err = f'<p class="err">{e(error)}</p>' if error else ""
    return page(f"Pay {amt}", head + f"""
<div class="card"><strong>1. Pay by UPI</strong>
<p class="muted">Scan with any UPI app (Google Pay, PhonePe, Paytm, BHIM), or tap the button on your phone.</p>
<div class="qr">{upi_qr_svg(field)}</div>
<div class="row"><a class="btn" href="{e(svc.upi_link(p))}">Open UPI app</a>
<span class="muted">UPI ID: <strong>{e(p.upi_id)}</strong></span></div></div>
<div class="card"><strong>2. Tell us the reference</strong>
<p class="muted">After paying, enter the UPI transaction reference (UTR, 12 digits) from your UPI app, so the
business can match your payment. Already paid? Find it in your UPI app's history.</p>{err}
<form method="post"><input name="reference" maxlength="40" required placeholder="UPI reference (UTR)"
aria-label="UPI reference"><div class="row"><input name="name" maxlength="120" placeholder="Your name (optional)"
aria-label="Your name" style="flex:1;min-width:200px"><button type="submit">I've paid</button></div></form></div>""")
