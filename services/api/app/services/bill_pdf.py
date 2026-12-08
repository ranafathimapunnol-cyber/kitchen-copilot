"""A supplier bill (invoice) as a PDF (owner request 5 Dec 2026).

The PDF lays out the bill exactly as recorded: lines, totals and payments
come from the stored bill and its payments; nothing is recalculated except
the balance (grand total minus payments). ReportLab is imported only when a
PDF is made. Uses the bundled Noto Sans fonts for the Rupee sign.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from app.core.clock import campus_timezone
from app.services.report_exports import FONT_BOLD, FONT_REGULAR, _register_fonts, format_day, format_inr, method_label


def _qty(value) -> str:
    d = Decimal(str(value or 0)).normalize()
    return format(d, "f")


def filename(bill: dict) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in str(bill.get("invoice_number") or bill["id"]))
    return f"bill-{safe.strip('-') or bill['id']}.pdf"


def render(bill: dict, *, campus: dict, supplier: dict, payments: list[dict], exported_by: str) -> bytes:
    """bill: serialize_purchase output. campus: name, address, phone, email.
    supplier: name, phone, email, address. payments: date, method, reference, amount."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    _register_fonts()
    ink, muted, rule, band, brand = (colors.HexColor(c) for c in
                                     ("#1F2937", "#6B7280", "#D1D5DB", "#F3F4F6", "#4F6B1F"))
    base = ParagraphStyle("base", fontName=FONT_REGULAR, fontSize=9, leading=12, textColor=ink)
    small = ParagraphStyle("small", parent=base, fontSize=8, leading=10.5, textColor=muted)
    right = ParagraphStyle("right", parent=base, alignment=2)
    bold_right = ParagraphStyle("bold_right", parent=right, fontName=FONT_BOLD)
    heading = ParagraphStyle("heading", parent=base, fontName=FONT_BOLD, fontSize=18, leading=22, textColor=brand)
    label = ParagraphStyle("label", parent=small, fontName=FONT_BOLD, textColor=muted)
    width = A4[0] - 30 * mm

    def para(text, style=base):
        return Paragraph(escape(str(text)) if text not in (None, "") else "—", style)

    def block(title: str, lines: list[str | None]) -> list:
        out = [Paragraph(escape(title.upper()), label)]
        out += [Paragraph(escape(line), base) for line in lines if line]
        return out

    # 1. Campus and title
    top = Table([[block(campus.get("name") or "Campus", [campus.get("address"), campus.get("phone"), campus.get("email")]),
                  [Paragraph("Supplier bill", ParagraphStyle("t", parent=heading, alignment=2)),
                   Paragraph(escape(f"Invoice {bill.get('invoice_number') or '—'}"), bold_right)]]],
                colWidths=[width * 0.55, width * 0.45])
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                             ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))

    # 2. Supplier and bill facts
    facts = [("Bill date", format_day(str(bill["purchase_date"]))),
             ("Due date", format_day(bill["due_date"]) if bill.get("due_date") else "Not given"),
             ("Purchase order", bill.get("purchase_order_number") or "None")]
    fact_table = Table([[Paragraph(escape(k), small), Paragraph(escape(v), right)] for k, v in facts],
                       colWidths=[width * 0.2, width * 0.25])
    fact_table.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                    ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    parties = Table([[block("Supplier", [supplier.get("name"), supplier.get("address"), supplier.get("phone"),
                                         supplier.get("email")]), fact_table]],
                    colWidths=[width * 0.55, width * 0.45])
    parties.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                 ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                 ("LINEABOVE", (0, 0), (-1, 0), 0.6, rule), ("TOPPADDING", (0, 0), (-1, -1), 6)]))

    # 3. Lines
    head = ["#", "Item", "Quantity", "Rate", "Amount"]
    rows = [[Paragraph(f"<b>{h}</b>", right if i >= 2 else base) for i, h in enumerate(head)]]
    for n, line in enumerate(bill["items"], start=1):
        name = escape(line.get("item_name") or f"Item #{line['item_id']}")
        if line.get("category_name"):
            name += f"<br/><font size='7.5' color='#6B7280'>{escape(line['category_name'])}</font>"
        rows.append([para(n), Paragraph(name, base),
                     para(f"{_qty(line['quantity'])} {line.get('unit_symbol') or ''}".strip(), right),
                     para(format_inr(line["unit_rate"]) if line.get("unit_rate") is not None else "—", right),
                     para(format_inr(line["line_total"]), right)])
    lines = Table(rows, colWidths=[width * w for w in (0.06, 0.44, 0.16, 0.16, 0.18)], repeatRows=1)
    lines.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), band), ("LINEBELOW", (0, 0), (-1, 0), 0.6, rule),
                               ("LINEBELOW", (0, 1), (-1, -1), 0.3, rule), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))

    # 4. Totals and balance
    grand = Decimal(str(bill["grand_total"]))
    paid = sum((Decimal(str(p["amount"])) for p in payments), Decimal("0"))
    balance = grand - paid
    total_rows = [("Subtotal", format_inr(bill["subtotal"]))]
    if Decimal(str(bill.get("discount") or 0)):
        total_rows.append(("Discount", "−" + format_inr(bill["discount"])))
    if Decimal(str(bill.get("extra_charges") or 0)):
        total_rows.append(("Extra charges", format_inr(bill["extra_charges"])))
    if Decimal(str(bill.get("tax_amount") or 0)):
        total_rows.append(("Tax", format_inr(bill["tax_amount"])))
    total_rows.append(("Grand total", format_inr(grand)))
    total_rows.append(("Paid", format_inr(paid)))
    total_rows.append(("Balance due" if balance >= 0 else "Overpaid", format_inr(abs(balance))))
    totals = Table([[para(k, bold_right if k in ("Grand total", "Balance due") else right),
                     para(v, bold_right if k in ("Grand total", "Balance due") else right)] for k, v in total_rows],
                   colWidths=[width * 0.25, width * 0.2], hAlign="RIGHT")
    grand_row = [k for k, _ in total_rows].index("Grand total")
    totals.setStyle(TableStyle([("LINEABOVE", (0, grand_row), (-1, grand_row), 0.6, rule),
                                ("LINEABOVE", (0, len(total_rows) - 1), (-1, len(total_rows) - 1), 0.6, rule),
                                ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))

    story = [top, Spacer(1, 6 * mm), parties, Spacer(1, 6 * mm), lines, Spacer(1, 4 * mm), totals]

    # 5. Payments
    if payments:
        story += [Spacer(1, 6 * mm), Paragraph("PAYMENTS", label), Spacer(1, 1.5 * mm)]
        prow = [[Paragraph(f"<b>{h}</b>", right if h == "Amount" else base) for h in ("Date", "Method", "Reference", "Amount")]]
        prow += [[para(format_day(str(p["payment_date"]))), para(method_label(p["payment_method"])),
                  para(p.get("reference_number")), para(format_inr(p["amount"]), right)] for p in payments]
        ptable = Table(prow, colWidths=[width * w for w in (0.2, 0.25, 0.35, 0.2)])
        ptable.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), band), ("LINEBELOW", (0, 1), (-1, -1), 0.3, rule),
                                    ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
        story.append(ptable)
    if bill.get("remarks"):
        story += [Spacer(1, 5 * mm), Paragraph("REMARKS", label), Paragraph(escape(bill["remarks"]), base)]

    moment = datetime.now(timezone.utc).astimezone(campus_timezone())
    footer = (f"Recorded in Kitchen Copilot · generated {moment.strftime('%d %b %Y, %H:%M')} {moment.tzname()} "
              f"by {exported_by}")

    def on_page(canvas, document):
        canvas.saveState()
        canvas.setFont(FONT_REGULAR, 7.5)
        canvas.setFillColor(muted)
        canvas.drawString(15 * mm, 9 * mm, footer)
        canvas.drawRightString(A4[0] - 15 * mm, 9 * mm, f"Page {document.page}")
        canvas.restoreState()

    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm,
                      bottomMargin=16 * mm, title=f"Supplier bill {bill.get('invoice_number') or bill['id']}",
                      author=exported_by).build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buffer.getvalue()
