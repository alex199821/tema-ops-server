"""The whole daily report for one day, in one go: the numbers and flags (from the database), the WhatsApp
message (Gemini writes the change lines, code checks them) and the PDF. Sending it is the next step.

Writes reports/daily/<day>.json (numbers, flags, message) and reports/daily/<day>.pdf, prints the message.

Usage:
  uv run python src/tema_ops/daily_report/run.py                          (yesterday)
  uv run python src/tema_ops/daily_report/run.py --day 2026-11-30 --no-ai   (code lines only, no Gemini)
  uv run python src/tema_ops/daily_report/run.py --day 2026-11-30 --light   (white PDF instead of black)
"""
import argparse
import datetime
from pathlib import Path

from tema_ops.daily_report import pdf
from tema_ops.daily_report.flags import connect, flagged_day, save
from tema_ops.daily_report.text import write


def make(day: datetime.date, folder: Path, ai: bool = True, dark: bool = pdf.DARK) -> dict:
    """The day's numbers with the message, saved; the PDF next to them. Returns the numbers."""
    with connect() as conn:
        numbers = write(flagged_day(day, folder, conn), ai=ai)
    save(folder, numbers)
    numbers["pdf"] = str(pdf.render(numbers, folder / f"{day}.pdf", dark=dark))
    return numbers


def main():
    parser = argparse.ArgumentParser(description="The daily report (message + PDF) for one day.")
    parser.add_argument("--day", type=datetime.date.fromisoformat,
                        default=datetime.date.today() - datetime.timedelta(days=1), help="default: yesterday")
    parser.add_argument("--reports", type=Path, default=Path("reports/daily"), help="where the day files go")
    parser.add_argument("--no-ai", action="store_true", help="only the code lines, no Gemini call")
    parser.add_argument("--light", action="store_true", help="white PDF instead of black")
    parser.add_argument("--send", action="store_true", help="send the PDF and message on WhatsApp (send.py)")
    args = parser.parse_args()
    print(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} daily report for {args.day}")
    numbers = make(args.day, args.reports, ai=not args.no_ai, dark=pdf.DARK and not args.light)
    print(numbers["message"])
    if numbers["message_notes"]:
        print("\n(" + "; ".join(numbers["message_notes"]) + ")")
    print(f"\nPDF: {numbers['pdf']}")
    if args.send:
        from tema_ops.daily_report.send import recipients, send
        for to in recipients():
            print(f"sent to …{to[-3:]}: {send(Path(numbers['pdf']), numbers['message'], to)}")


if __name__ == "__main__":
    main()
