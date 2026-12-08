"""The alert email: one professionally designed, responsive HTML layout (with
a plain-text twin) used for every alert email Kitchen Copilot sends:
automation rules, the classic rules, escalations, acknowledgement reminders,
recovery notices and the SMTP test (owner request 6 Dec 2026: one template,
no template management).

The keys in TEMPLATES are not separate designs. They only choose the
opening line and the subject prefix of the same layout, so an escalation
reads "Escalated" and a recovery reads "Back to normal".

The layout is table-based with inline styles (Gmail, Outlook and phone mail
apps ignore <style> blocks and modern CSS), 600px wide and fluid below that.
Every dynamic value is HTML-escaped; links are built only from the app's own
paths on FRONTEND_BASE_URL, never from data. Optional details that are
missing are simply left out.

A rule may override the subject and the opening line with placeholders from
a fixed list; anything else in braces is left as typed:

    {{alert.title}} {{alert.severity}} {{alert.message}} {{rule.name}}
    {{campus.name}} {{recipient.name}} {{date}} {{record.link}}
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass

from app.core.config import settings

# Opening line and subject prefix per kind of email; one design for all.
TEMPLATES = {
    "ALERT": {"label": "Alert", "intro": "A new alert requires your attention.", "prefix": None},
    "LOW_STOCK": {"label": "Low stock", "intro": "A new alert requires your attention.", "prefix": None},
    "FOOD_WASTE": {"label": "Food waste", "intro": "A new alert requires your attention.", "prefix": None},
    "OVERDUE_DELIVERY": {"label": "Overdue delivery", "intro": "A new alert requires your attention.", "prefix": None},
    "STAFF_INSPECTION": {"label": "Staff inspection", "intro": "A new alert requires your attention.", "prefix": None},
    "OVERDUE_TASK": {"label": "Overdue task", "intro": "A new alert requires your attention.", "prefix": None},
    "SUPPLIER_BILL": {"label": "Supplier bill", "intro": "A new alert requires your attention.", "prefix": None},
    "ESCALATION": {"label": "Escalation", "prefix": "ESCALATED",
                   "intro": "This alert has not been handled in time and has been escalated to you."},
    "ACK_REMINDER": {"label": "Acknowledgement reminder", "prefix": "REMINDER",
                     "intro": "This alert is still waiting for you to acknowledge it."},
    "RECOVERY": {"label": "Recovered", "prefix": "RESOLVED",
                 "intro": "The condition that raised this alert is no longer met. The alert was resolved automatically."},
    "TEST": {"label": "Test email", "prefix": "TEST",
             "intro": "This is a test email from Kitchen Copilot. Email delivery is working."},
}
SOURCE_TEMPLATES = {"INVENTORY": "LOW_STOCK", "STOCK_MOVEMENTS": "LOW_STOCK", "WASTE": "FOOD_WASTE",
                    "CONSUMPTION": "ALERT", "HEADCOUNT": "ALERT", "INSPECTIONS": "STAFF_INSPECTION",
                    "TASKS": "OVERDUE_TASK", "PURCHASE_ORDERS": "OVERDUE_DELIVERY", "DELIVERIES": "OVERDUE_DELIVERY",
                    "SUPPLIER_BILLS": "SUPPLIER_BILL"}
# (text, background, accent bar) per severity.
SEVERITY_STYLE = {
    "CRITICAL": ("#b42318", "#fee4e2", "#d92d20"),
    "HIGH": ("#b54708", "#fef0c7", "#f79009"),
    "MEDIUM": ("#175cd3", "#d1e9ff", "#2e90fa"),
    "LOW": ("#344054", "#eaecf0", "#98a2b3"),
    "INFO": ("#344054", "#eaecf0", "#98a2b3"),
}
STATUS_LABELS = {"OPEN": "New", "ACKNOWLEDGED": "Acknowledged", "RESOLVED": "Resolved", "DISMISSED": "Dismissed"}
BRAND, BRAND_DARK, INK, MUTED, RULE, CANVAS = "#718f2c", "#293918", "#101828", "#667085", "#eaecf0", "#f2f4f7"
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
PLACEHOLDER = re.compile(r"\{\{\s*([a-z_.]+)\s*\}\}")
PLACEHOLDERS = ("alert.title", "alert.severity", "alert.message", "rule.name", "campus.name", "recipient.name",
                "date", "record.link")


@dataclass
class EmailContent:
    subject: str
    text: str
    html: str


def absolute_link(path: str | None) -> str | None:
    """A full link for the email, only when the web address is known and
    the path is one of the app's own (never an outside address)."""
    base = (settings.FRONTEND_BASE_URL or "").strip().rstrip("/")
    if not base or not path or not path.startswith("/") or path.startswith("//"):
        return None
    return f"{base}{path}"


def fill(text: str | None, values: dict) -> str:
    if not text:
        return ""
    return PLACEHOLDER.sub(lambda m: str(values.get(m.group(1), m.group(0))), text)


def _clean(value) -> str:
    return " ".join(str(value).split()) if value not in (None, "") else ""


SMALL_WORDS = {"a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to"}


def headline(text: str) -> str:
    """"Food waste" -> "Food Waste"; "Inventory and stock" -> "Inventory and Stock"."""
    words = _clean(text).split(" ")
    return " ".join(w if (i and w.lower() in SMALL_WORDS) or w[:1].isupper() else w[:1].upper() + w[1:]
                    for i, w in enumerate(words))


def default_subject(template: str, *, severity: str, title: str, campus: str, category: str | None) -> str:
    """"[HIGH] Food Waste Alert – Campus"; an escalation, reminder, recovery
    or test says so first."""
    sev = (severity or "INFO").upper()
    prefix = TEMPLATES.get(template, TEMPLATES["ALERT"])["prefix"]
    tag = f"[{prefix} · {sev}]" if prefix and prefix != "TEST" else f"[{prefix or sev}]"
    if template == "TEST":
        return f"{tag} Kitchen Copilot email check – {campus}"
    what = f"{headline(category)} Alert" if category else title
    return f"{tag} {what} – {campus}"


def render(template: str, *, title: str, message: str, severity: str, campus: str, recipient: str, day: str,
           rule: str | None = None, facts: list[tuple[str, str]] | None = None, record_link: str | None = None,
           alert_link: str | None = None, subject: str | None = None, intro: str | None = None,
           note: str | None = None, category: str | None = None, triggered: str | None = None,
           condition: str | None = None, status: str | None = None, record: str | None = None) -> EmailContent:
    """The alert email. `facts` are the measured values ("Waste percentage",
    "25.00%"); `condition` is the rule's condition in words; `record` names
    the affected item, task, inspection or bill. All optional parts are
    skipped when empty."""
    spec = TEMPLATES.get(template, TEMPLATES["ALERT"])
    severity = (severity or "INFO").upper()
    record_url, alert_url = absolute_link(record_link), absolute_link(alert_link)
    status_label = STATUS_LABELS.get((status or "").upper(), _clean(status).title()) if status else ""
    values = {"alert.title": title, "alert.severity": severity.title(), "alert.message": message, "rule.name": rule or "",
              "campus.name": campus, "recipient.name": recipient, "date": day, "record.link": record_url or ""}
    subject_text = fill(subject, values) or default_subject(template, severity=severity, title=title, campus=campus,
                                                            category=category)
    subject_text = " ".join(subject_text.split())[:250]
    intro_text = _clean(fill(intro, values)) or spec["intro"]
    measured = [(_clean(k), _clean(v)) for k, v in (facts or []) if _clean(k) and _clean(v)]
    # One measured value reads "Current value: Waste percentage 25.00%";
    # several are listed under their own names.
    if len(measured) == 1:
        values_rows = [("Current value", f"{measured[0][0]}: {measured[0][1]}")]
    else:
        values_rows = measured
    details = [(k, _clean(v)) for k, v in (
        ("Campus", campus), ("Category", category[:1].upper() + category[1:] if category else None), ("Rule", rule),
        ("Condition", condition), *values_rows, ("Affected record", record), ("Triggered", triggered or day),
        ("Status", status_label)) if _clean(v)]
    sev_text, sev_bg, sev_bar = SEVERITY_STYLE.get(severity, SEVERITY_STYLE["INFO"])

    # ---------------------------------------------------------- plain text
    lines = ["KITCHEN COPILOT", "", f"Hello {recipient},", "", intro_text, "", f"{severity} SEVERITY", title]
    if _clean(message):
        lines += ["", _clean(message)]
    lines += ["", "Alert details:"] + [f"- {k}: {v}" for k, v in details]
    if note:
        lines += ["", _clean(note)]
    if alert_url:
        lines += ["", f"View alert: {alert_url}"]
    if record_url:
        lines += [f"Open the record: {record_url}"]
    if not alert_url and not record_url and template != "TEST":
        lines += ["", "Open Kitchen Copilot > Alerts to acknowledge or resolve this alert."]
    lines += ["", "—", "This notification was automatically generated by Kitchen Copilot.",
              f"You receive it because an alert rule for {campus} lists you as a recipient."]

    # ---------------------------------------------------------- HTML
    e = html.escape
    detail_rows = "".join(
        f'<tr><td style="padding:10px 0;border-top:1px solid {RULE};color:{MUTED};font-size:13px;width:38%;'
        f'vertical-align:top;">{e(k)}</td><td style="padding:10px 0;border-top:1px solid {RULE};color:{INK};'
        f'font-size:13px;font-weight:600;vertical-align:top;">{e(v)}</td></tr>'
        for k, v in details)
    button = (
        f'<table role="presentation" cellspacing="0" cellpadding="0" style="margin:24px 0 4px;"><tr>'
        f'<td style="border-radius:8px;background:{BRAND_DARK};">'
        f'<a href="{e(alert_url, quote=True)}" style="display:inline-block;padding:12px 26px;font-family:{FONT};'
        f'font-size:15px;font-weight:600;color:#ffffff;text-decoration:none;border-radius:8px;">View Alert</a>'
        f'</td></tr></table>') if alert_url else ""
    record_line = (f'<p style="margin:10px 0 0;font-size:13px;color:{MUTED};">or <a href="{e(record_url, quote=True)}" '
                   f'style="color:{BRAND};font-weight:600;text-decoration:underline;">open the affected record</a></p>'
                   ) if record_url else ""
    fallback = (f'<p style="margin:22px 0 0;font-size:13px;color:{MUTED};">Open Kitchen Copilot &rsaquo; Alerts to '
                f'acknowledge or resolve this alert.</p>') if not alert_url and not record_url and template != "TEST" else ""
    note_block = (f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin:18px 0 0;">'
                  f'<tr><td style="padding:12px 14px;border-left:3px solid {sev_bar};background:{CANVAS};'
                  f'border-radius:0 8px 8px 0;font-size:13px;line-height:1.5;color:{INK};">{e(_clean(note))}</td></tr>'
                  f'</table>') if note else ""
    message_block = (f'<p style="margin:10px 0 0;font-size:15px;line-height:1.6;color:#344054;">{e(_clean(message))}</p>'
                     if _clean(message) else "")
    details_block = (f'<p style="margin:26px 0 6px;font-size:12px;font-weight:700;letter-spacing:.06em;'
                     f'text-transform:uppercase;color:{MUTED};">Alert details</p>'
                     f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
                     f'style="border-bottom:1px solid {RULE};">{detail_rows}</table>') if detail_rows else ""
    preheader = e(f"{severity.title()} · {title}"[:140])

    body = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="x-apple-disable-message-reformatting"><meta name="color-scheme" content="light only">
<meta name="supported-color-schemes" content="light"><title>{e(subject_text)}</title></head>
<body style="margin:0;padding:0;background:{CANVAS};-webkit-text-size-adjust:100%;">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:{CANVAS};">{preheader}</div>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:{CANVAS};">
<tr><td align="center" style="padding:28px 12px;font-family:{FONT};">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:600px;">
<tr><td style="padding:0 4px 16px;">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr>
<td style="vertical-align:middle;">
<table role="presentation" cellspacing="0" cellpadding="0"><tr>
<td style="width:34px;height:34px;border-radius:9px;background:{BRAND_DARK};color:#d9f18d;font-size:14px;font-weight:800;
text-align:center;vertical-align:middle;font-family:{FONT};">KC</td>
<td style="padding-left:10px;font-size:16px;font-weight:700;color:{INK};font-family:{FONT};">Kitchen Copilot</td>
</tr></table></td>
<td align="right" style="vertical-align:middle;font-size:12px;color:{MUTED};font-family:{FONT};">{e(campus)}</td>
</tr></table></td></tr>
<tr><td style="background:#ffffff;border:1px solid {RULE};border-radius:14px;overflow:hidden;">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0">
<tr><td style="height:4px;line-height:4px;font-size:0;background:{sev_bar};">&nbsp;</td></tr>
<tr><td style="padding:28px 32px 30px;font-family:{FONT};">
<p style="margin:0 0 4px;font-size:14px;color:#344054;">Hello {e(recipient)},</p>
<p style="margin:0 0 20px;font-size:14px;line-height:1.55;color:#344054;">{e(intro_text)}</p>
<span style="display:inline-block;padding:4px 10px;border-radius:999px;background:{sev_bg};color:{sev_text};
font-size:11px;font-weight:700;letter-spacing:.06em;">{e(severity)} SEVERITY</span>
<h1 style="margin:12px 0 0;font-size:22px;line-height:1.3;font-weight:700;color:{INK};">{e(title)}</h1>
{message_block}
{details_block}
{note_block}
{button}{record_line}{fallback}
</td></tr></table></td></tr>
<tr><td style="padding:20px 8px 0;font-family:{FONT};font-size:12px;line-height:1.6;color:{MUTED};text-align:center;">
This notification was automatically generated by <strong style="color:#344054;">Kitchen Copilot</strong>.<br>
You receive it because an alert rule for {e(campus)} lists you as a recipient.<br>
Kitchen Copilot never asks for passwords by email.
</td></tr></table></td></tr></table></body></html>"""
    return EmailContent(subject_text, "\n".join(lines), body)


def catalogue() -> list[dict]:
    return [{"key": k, "label": v["label"], "heading": v["label"], "intro": v["intro"]} for k, v in TEMPLATES.items()]
