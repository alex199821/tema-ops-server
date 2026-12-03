"""Step 5 of the daily report: send the PDF with the message as its caption, one WhatsApp bubble.

For now a free-form message: it only arrives inside WhatsApp's 24-hour window (the person wrote to the
bot in the last 24 hours). The approved templates for a first message come next.
Goes to REPORT_TO in .env (comma-separated), else to the first WHATSAPP_ALLOWED_NUMBERS.
"""
import os
from pathlib import Path

import httpx

CAPTION_MAX = 1024  # WhatsApp's limit for a document caption


def recipients() -> list:
    numbers = os.environ.get("REPORT_TO") or os.environ["WHATSAPP_ALLOWED_NUMBERS"].split(",")[0]
    return [n.strip() for n in numbers.split(",") if n.strip()]


def send(pdf: Path, caption: str, to: str) -> str:
    """Uploads the PDF to Meta and sends it with the caption; returns Meta's message id."""
    base = f"https://graph.facebook.com/v25.0/{os.environ['WHATSAPP_PHONE_NUMBER_ID']}"
    headers = {"Authorization": f"Bearer {os.environ['WHATSAPP_TOKEN']}"}
    up = httpx.post(f"{base}/media", headers=headers, timeout=60,
                    data={"messaging_product": "whatsapp", "type": "application/pdf"},
                    files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")})
    up.raise_for_status()
    sent = httpx.post(f"{base}/messages", headers=headers, timeout=60, json={
        "messaging_product": "whatsapp", "to": to, "type": "document",
        "document": {"id": up.json()["id"], "filename": f"Tema · {pdf.stem}.pdf", "caption": caption[:CAPTION_MAX]}})
    sent.raise_for_status()
    return sent.json()["messages"][0]["id"]
