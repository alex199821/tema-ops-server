"""Step 5 of the daily report: send the PDF and the message on WhatsApp, with an approved Utility template.

A template is the only way to message someone who hasn't written to the bot in the last 24 hours. Its text
is fixed (approved by Meta); code fills in the date, the change lines and the Wolt rating lines. A fill-in
can't hold a line break or be empty, so there is one template per number of change lines:
daily_report_quiet (none), daily_report_1 … daily_report_5; the same for weekly_report_* and
monthly_report_*. Their text is the same as text.message().
The PDF goes in as the template's document header.

Goes to REPORT_TO in .env (comma-separated), else to the first WHATSAPP_ALLOWED_NUMBERS.
If Meta hasn't approved the template, it refuses the message and this raises (run_job.py reports it).
"""
import os
from pathlib import Path

import httpx

from tema_ops.daily_report.text import stars, title

LANGUAGE = "ka"
NO_RATINGS = "⭐ Wolt: შეფასება არ ყოფილა"  # a fill-in can't be empty
NOTHING = "—"


KINDS = {None: ("daily_report", "", "% — წინა 4 კვირის იმავე დღის საშუალოსთან შედარებით"),
         "week": ("weekly_report", "კვირის რეპორტი · ", "% — წინა 4 კვირის საშუალოსთან შედარებით"),
         "month": ("monthly_report", "თვის რეპორტი · ", "% — წინა 4 თვის დღიურ საშუალოსთან შედარებით")}


def body(changes: int, kind: str | None = None) -> str:
    """The body text of a template, exactly as submitted to Meta (daily: 3 Dec 2026)."""
    _, label, compared = KINDS[kind]
    end = "📎 დეტალური რეპორტი მიმაგრებულია PDF ფაილად.\n\nთუ დამატებითი კითხვები ან თხოვნები გაქვთ, აქ ვარ, რომ დაგეხმაროთ!"
    if changes == 0:
        return f"თემა · {label}{{{{1}}}}\n\n✅ ყველა ფილიალი სტაბილურია.\n{{{{2}}}}\n\n" + end
    numbered = "\n".join(f"{i}. {{{{{i + 1}}}}}" for i in range(1, changes + 1))
    return (f"თემა · {label}{{{{1}}}}\n\n⚠️ {changes} ცვლილება:\n{numbered}\n\n{{{{{changes + 2}}}}}\n{{{{{changes + 3}}}}}\n\n"
            f"დანარჩენი სტაბილურია ✅\n{compared}\n\n" + end)


def recipients() -> list:
    numbers = os.environ.get("REPORT_TO") or os.environ["WHATSAPP_ALLOWED_NUMBERS"].split(",")[0]
    return [n.strip() for n in numbers.split(",") if n.strip()]


def template(numbers: dict) -> tuple:
    """(template name, its body fill-ins in order) for the message."""
    kind = (numbers.get("period") or {}).get("kind")
    prefix, label, _ = KINDS[kind]
    when = title(numbers).removeprefix(label)  # the date, the week's dates or the month
    lines, counted = numbers["message_lines"], kind is not None
    if not lines:
        return f"{prefix}_quiet", [when, (stars(numbers["wolt"], True, counted) or [NO_RATINGS])[0]]
    rating = (stars(numbers["wolt"], False, counted) + [NOTHING])[:2]  # without Wolt data there is only 1 line
    return f"{prefix}_{len(lines)}", [when, *lines, *rating]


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
