"""The whole daily report for one day, in one go: the numbers and flags (from the database), the WhatsApp
message (Gemini writes the change lines, code checks them) and the PDF. Sending it is the next step.

Writes reports/daily/<day>.json (numbers, flags, message) and reports/daily/<day>.pdf, prints the message.

Usage:
  uv run python src/tema_ops/daily_report/run.py                          (yesterday)
  uv run python src/tema_ops/daily_report/run.py --period week            (last week, Mon–Sun; month: last month)
  uv run python src/tema_ops/daily_report/run.py --day 2026-11-30 --no-ai   (code lines only, no Gemini)
  uv run python src/tema_ops/daily_report/run.py --day 2026-11-30 --light   (white PDF instead of black)
"""
import argparse
import datetime
import json
from pathlib import Path

from tema_ops.daily_report import pdf, periods
from tema_ops.daily_report.flags import connect, flagged_day
from tema_ops.daily_report.text import write


FOLDERS = {"day": "daily", "week": "weekly", "month": "monthly"}


def make(day: datetime.date, folder: Path, ai: bool = True, dark: bool = pdf.DARK, period: str = "day") -> dict:
    """The day's (or the week's / month's starting that day) numbers with the message, saved as
    <folder>/<day>.json (a month: <YYYY-MM>.json); the PDF next to them. Returns the numbers."""
    with connect() as conn:
        found = flagged_day(day, folder, conn) if period == "day" else periods.numbers(period, day, conn)
    numbers = write(found, ai=ai)
    name = f"{day:%Y-%m}" if period == "month" else str(day)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps(numbers, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    numbers["pdf"] = str(pdf.render(numbers, folder / f"{name}.pdf", dark=dark))
    return numbers


def main():
    parser = argparse.ArgumentParser(description="The daily report (message + PDF) for one day.")
    parser.add_argument("--period", choices=["day", "week", "month"], default="day")
    parser.add_argument("--day", type=datetime.date.fromisoformat,
                        help="the day, or the week's / month's first day; default: the last complete one")
    parser.add_argument("--reports", type=Path, default=Path("reports"), help="the folder with daily/ weekly/ monthly/")
    parser.add_argument("--no-ai", action="store_true", help="only the code lines, no Gemini call")
    parser.add_argument("--light", action="store_true", help="white PDF instead of black")
    parser.add_argument("--send", action="store_true", help="send the PDF and message on WhatsApp (send.py)")
    args = parser.parse_args()
    today = datetime.date.today()
    day = args.day or (today - datetime.timedelta(days=1) if args.period == "day" else periods.last_complete(args.period, today))
    print(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {args.period} report for {day}")
    numbers = make(day, args.reports / FOLDERS[args.period], ai=not args.no_ai, dark=pdf.DARK and not args.light,
                   period=args.period)
    print(numbers["message"])
    if numbers["message_notes"]:
        print("\n(" + "; ".join(numbers["message_notes"]) + ")")
    print(f"\nPDF: {numbers['pdf']}")
    if args.send:
        from tema_ops.daily_report.send import recipients, send
        for to in recipients():
            print(f"sent to …{to[-3:]}: {send(Path(numbers['pdf']), numbers, to)}")


if __name__ == "__main__":
    main()
