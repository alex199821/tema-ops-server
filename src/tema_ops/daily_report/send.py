"""Step 5 of the daily report: send the PDF and the message on WhatsApp, with an approved Utility template.

A template is the only way to message someone who hasn't written to the bot in the last 24 hours. Its text
is fixed (approved by Meta); code fills in the date, the change lines and the Wolt rating lines. A fill-in
can't hold a line break or be empty, so there is one template per number of change lines:
daily_report_quiet (none) and tema_report_1 … tema_report_5, shared by the daily, weekly and monthly
report (what the report is about and the comparison line are fill-ins). Their text is the same as
text.message().
The PDF goes in as the template's document header.

Goes to REPORT_TO in .env (comma-separated), else to the first WHATSAPP_ALLOWED_NUMBERS.
If Meta hasn't approved the template, it refuses the message and this raises (run_job.py reports it).
"""
import os
from pathlib import Path

import httpx

from tema_ops.daily_report.text import ATTACHED, CLOSING, INTRO, compared, stars, title

LANGUAGE = "ka"
NO_RATINGS = "⭐ Wolt: შეფასება არ ყოფილა"  # a fill-in can't be empty
NOTHING = "—"


QUIET = "daily_report_quiet"  # a day, week or month without changes
CHANGES = "tema_report_{}"   # 1 to 5 change lines; shared by the daily, weekly and monthly report


def body(changes: int) -> str:
    """The body text of a template, exactly as submitted to Meta (3 Dec 2026). {{1}} = what the report is
    about (the day, "კვირის რეპორტი · …" or "თვის რეპორტი · …"); with changes, the last fill-in is the
    comparison line."""
    end = f"{ATTACHED}\n\n{CLOSING}"
    if changes == 0:
        return "თემა · {{1}}\n\n✅ ყველა ფილიალი სტაბილურია.\n{{2}}\n\n" + end
    numbered = "\n".join(f"{i}. {{{{{i + 1}}}}}" for i in range(1, changes + 1))
    return (f"თემა · {{{{1}}}}\n\n{INTRO}\n\n⚠️ {changes} ცვლილება:\n{numbered}\n\n"
            f"{{{{{changes + 2}}}}}\n{{{{{changes + 3}}}}}\n\nდანარჩენი სტაბილურია ✅\n{{{{{changes + 4}}}}}\n\n" + end)


def recipients() -> list:
    numbers = os.environ.get("REPORT_TO") or os.environ["WHATSAPP_ALLOWED_NUMBERS"].split(",")[0]
    return [n.strip() for n in numbers.split(",") if n.strip()]


def template(numbers: dict) -> tuple:
    """(template name, its body fill-ins in order) for the message."""
    counted = bool(numbers.get("period"))
    lines = numbers["message_lines"]
    if not lines:
        return QUIET, [title(numbers), (stars(numbers["wolt"], True, counted) or [NO_RATINGS])[0]]
    rating = (stars(numbers["wolt"], False, counted) + [NOTHING])[:2]  # without Wolt data there is only 1 line
    return CHANGES.format(len(lines)), [title(numbers), *lines, *rating, compared(numbers)]


def send(pdf: Path, numbers: dict, to: str) -> str:
    """Uploads the PDF to Meta and sends the day's template with it; returns Meta's message id."""
    base = f"https://graph.facebook.com/v25.0/{os.environ['WHATSAPP_PHONE_NUMBER_ID']}"
    headers = {"Authorization": f"Bearer {os.environ['WHATSAPP_TOKEN']}"}
    up = httpx.post(f"{base}/media", headers=headers, timeout=60,
                    data={"messaging_product": "whatsapp", "type": "application/pdf"},
                    files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")})
    up.raise_for_status()
    name, fills = template(numbers)
    sent = httpx.post(f"{base}/messages", headers=headers, timeout=60, json={
        "messaging_product": "whatsapp", "to": to, "type": "template",
        "template": {"name": name, "language": {"code": LANGUAGE}, "components": [
            {"type": "header", "parameters": [{"type": "document", "document": {
                "id": up.json()["id"], "filename": f"Tema · {pdf.stem}.pdf"}}]},
            {"type": "body", "parameters": [{"type": "text", "text": f} for f in fills]}]}})
    if sent.is_error:
        raise RuntimeError(f"Meta refused {name}: {sent.status_code} {sent.text[:400]}")
    return sent.json()["messages"][0]["id"]
