"""Step 3 of the daily report: the WhatsApp message for Nino, in the format the owner approved.

The change lines come from flags.py. Gemini (AI_MODEL) writes them from the flags' facts; it only puts
facts into words. Code checks every line it gets back (only the facts' numbers, the change % with its
sign, one line, short). If Gemini fails, is slow, or any line fails the check, the whole message gets
the plain code lines (describe) instead: never a mix of the two (the owner's choice, 3 Dec 2026).
Everything else in the message (the date, "⚠️ N ცვლილება", the ratings, the closing lines) is always
written by code.

Usage:
  uv run python src/tema_ops/daily_report/text.py --day 2026-11-30            (Gemini writes the lines)
  uv run python src/tema_ops/daily_report/text.py --day 2026-11-30 --no-ai    (only the code lines)
"""
import argparse
import datetime
import json
import re
import time
from collections import Counter
from pathlib import Path

from tema_ops.daily_report.flags import MAX_LINES, at, connect, describe, flagged_day, percent, save, without

MONTHS = ["იანვარი", "თებერვალი", "მარტი", "აპრილი", "მაისი", "ივნისი", "ივლისი", "აგვისტო", "სექტემბერი",
          "ოქტომბერი", "ნოემბერი", "დეკემბერი"]
WEEKDAYS = ["ორშაბათი", "სამშაბათი", "ოთხშაბათი", "ხუთშაბათი", "პარასკევი", "შაბათი", "კვირა"]
COMMENT_MAX = 80  # a long customer comment is cut here in the message (the PDF has it all)
# The last line of every message (the owner's wish). A reply from Nino also opens WhatsApp's 24-hour
# window, in which the bot may answer her freely.
CLOSING = "თუ დამატებითი კითხვები ან თხოვნები გაქვთ, აქ ვარ, რომ დაგეხმაროთ!"
ATTACHED = "📎 დეტალური რეპორტი მიმაგრებულია PDF ფაილად."  # every message goes out with the day's PDF
INTRO = "ეს არის თქვენ მიერ მოთხოვნილი ოპერაციული რეპორტი თემას ანგარიშისთვის."  # on days with changes

PROMPT = """You write the change lines of a short daily WhatsApp report for the CEO of Tema, a fast-food and
coffee chain in Tbilisi. Code has already found what changed in the report's period (a day, a week or a month); you only put each
fact into words.

Rules:
- One line per fact, in Georgian, in the same order. Return only JSON: {"lines": ["...", "..."]} with exactly
  as many lines as facts.
- Each line says what, where and how much. Start with the branch or the product.
- Copy every number exactly as given (e.g. "−38%", "13:00–21:00", "18"). Never add, round or work out any
  other number.
- At most 110 characters, no line breaks, no emoji, no "!", no judging words (კარგი, ცუდი, საგანგაშო…).
- Never guess a reason. Only for kind "closed": say plainly that the branch was not working in those hours.
- "total" = all branches together, store and Wolt revenue added up ("without" = new branches left out of it:
  say so); start the line with "სულ".
- "store" = sales in the branch (not Wolt); "wolt" = Wolt delivery orders; "zero" = the product sold nothing
  there although it usually sells the given number in such a period; "product" = the product sold more or less than the
  period as a whole would explain.
- The rest of the message (the date, ratings, the closing lines) is added by code: don't write it.
- "plain" is how code says it: say the same fact, just more naturally."""


def heading(day: datetime.date) -> str:
    return f"თემა · {day.day} {MONTHS[day.month - 1]} {day.year}, {WEEKDAYS[day.weekday()]}"


def date_range(first: datetime.date, last: datetime.date) -> str:
    """23–29 ნოემბერი 2026; 30 ნოემბერი – 6 დეკემბერი 2026; 29 დეკემბერი 2025 – 4 იანვარი 2026"""
    if (first.year, first.month) == (last.year, last.month):
        return f"{first.day}–{last.day} {MONTHS[last.month - 1]} {last.year}"
    year = f" {first.year}" if first.year != last.year else ""
    return f"{first.day} {MONTHS[first.month - 1]}{year} – {last.day} {MONTHS[last.month - 1]} {last.year}"


def title(numbers: dict) -> str:
    """What the report is about, after "თემა · ": the day, or "კვირის რეპორტი · 23–29 ნოემბერი 2026"."""
    p = numbers.get("period")
    if not p:
        return heading(datetime.date.fromisoformat(numbers["day"])).removeprefix("თემა · ")
    first, last = datetime.date.fromisoformat(p["start"]), datetime.date.fromisoformat(p["end"])
    if p["kind"] == "week":
        return f"კვირის რეპორტი · {date_range(first, last)}"
    return f"თვის რეპორტი · {MONTHS[first.month - 1]} {first.year}"


def compared(numbers: dict) -> str:
    kind = (numbers.get("period") or {}).get("kind")
    return {"week": "% — წინა 4 კვირის საშუალოსთან შედარებით",
            "month": "% — წინა 4 თვის დღიურ საშუალოსთან შედარებით"}.get(
        kind, "% — წინა 4 კვირის იმავე დღის საშუალოსთან შედარებით")


def rating(r: dict) -> str:
    comment = r["comment"].strip().replace("\n", " ")
    if len(comment) > COMMENT_MAX:
        comment = comment[:COMMENT_MAX].rstrip() + "…"
    return f"{r['branch']}, {r['rating']}★, " + (f"„{comment}“" if comment else "კომენტარის გარეშე")


SAME_RATING = 0.05  # ★: closer to the normal than this is "the same" (a couple of ratings move it this much)


def versus(now: float, normal: float) -> str:
    """4.7, 4.5 -> "4.70 (ჩვეულებრივ 4.50) — უკეთესი": an average rating next to its normal, in words."""
    word = "იგივე" if abs(now - normal) < SAME_RATING else "უკეთესი" if now > normal else "უარესი"
    return f"{now:.2f} (ჩვეულებრივ {normal:.2f}) — {word}"


def stars(wolt: dict, quiet: bool, counted: bool = False) -> list:
    """The Wolt ratings lines. counted = a week or a month: the average rating against its normal (the 4
    periods before; periods.ratings_trend), or, without one, the bad ratings per branch."""
    if not wolt["branches"]:
        return ["⭐ Wolt: ამ დღის მონაცემები არ გვაქვს"]
    trend = wolt.get("ratings") or {}
    now = (trend.get("periods") or [{}])[-1]
    if counted and trend.get("normal") is not None and now.get("average") is not None:
        line = f"⭐ Wolt-ის საშუალო შეფასება: {versus(now['average'], trend['normal'])}"
        if quiet:
            return [line]
        bad = (f"ცუდი შეფასება: {now['bad']} (სულ {now['rated']} შეფასებიდან), სია PDF-ში" if now["bad"]
               else f"ცუდი შეფასება არ ყოფილა (სულ {now['rated']} შეფასება)")
        return [line, bad]
    good, bad = wolt["total"]["good"], wolt["bad_ratings"]
    if bad and counted:
        per = Counter(r["branch"] for r in bad).most_common()
        return [f"⭐ Wolt: {len(bad)} ცუდი შეფასება (" + ", ".join(f"{b} {n}" for b, n in per) + "), სრული სია PDF-ში",
                f"ასევე იყო {good} დადებითი შეფასება"]
    if bad:
        return [f"⭐ Wolt: {len(bad)} ცუდი შეფასება — " + "; ".join(rating(r) for r in bad),
                f"ასევე იყო {good} დადებითი შეფასება"]
    if quiet:
        return [f"⭐ {good} დადებითი შეფასება"] if good else []
    return ["⭐ Wolt: ცუდი შეფასება არ ყოფილა", f"ასევე იყო {good} დადებითი შეფასება"]


def message(numbers: dict, lines: list) -> str:
    """The whole message: lines = the change lines, at most 5, most important first."""
    top, counted = f"თემა · {title(numbers)}", bool(numbers.get("period"))
    if not lines:
        return "\n".join([top, "", "✅ ყველა ფილიალი სტაბილურია.", *stars(numbers["wolt"], True, counted),
                          "", ATTACHED, "", CLOSING])
    return "\n".join([top, "", INTRO, "", f"⚠️ {len(lines)} ცვლილება:",
                      *[f"{i}. {line}" for i, line in enumerate(lines, 1)], "",
                      *stars(numbers["wolt"], False, counted), "",
                      "დანარჩენი სტაბილურია ✅", compared(numbers), "",
                      ATTACHED, "", CLOSING])


def facts(flags: list) -> list:
    """What Gemini gets: each flag's facts, the numbers already written out, plus the code line."""
    out = []
    for i, f in enumerate(flags, 1):
        fact = {"n": i, "kind": f["kind"], "plain": describe(f)}
        for name in ("branch", "product"):
            if f.get(name):
                fact[name] = f[name]
        if f["kind"] == "product":
            fact["where"] = "ყველა ფილიალი" if f["where"] == "all" else [at(b) for b in f["where"]]
        if f["kind"] == "total":
            fact["of"] = "ფილიალები + Wolt"
            if f["without"]:
                fact["without"] = without(f["without"])
        if f["kind"] == "closed":
            fact["hours"] = [f"{a:02d}:00–{b:02d}:00" for a, b in f["hours"]]
        for name in ("change", "wolt_change"):
            if f.get(name) is not None:
                fact[name] = percent(f[name])
        if f["kind"] == "zero":
            fact["usual"] = str(round(f["normal"]))
        out.append(fact)
    return out


def check(line, fact: dict) -> str | None:
    """None if Gemini's line can be sent, else what is wrong with it."""
    if not isinstance(line, str) or not line.strip():
        return "empty"
    if "\n" in line or len(line) > 160:
        return "too long or more than one line"
    extra = set(re.findall(r"\d+", line)) - set(re.findall(r"\d+", json.dumps(fact, ensure_ascii=False)))
    if extra:
        return f"numbers that are not in the facts: {sorted(extra)}"
    for p in re.findall(r"[+−]\d+%", fact["plain"]):
        if p not in line.replace("-", "−"):
            return f"{p} is missing"
    return None


def ai_lines(flags: list, model=None) -> tuple:
    """Gemini's lines if all of them pass the check, else all the code lines: (lines, notes)."""
    given = facts(flags)
    plain = [f["plain"] for f in given]
    try:
        if model is None:
            from tema_ops.agent.model import get_model  # only loaded with --ai
            model = get_model(timeout=30)
        started = time.time()
        reply = model.invoke([("system", PROMPT), ("human", json.dumps(given, ensure_ascii=False, indent=1))])
        took = time.time() - started
        text = reply.text.strip().removeprefix("```json").removesuffix("```").strip()
        lines = json.loads(text)["lines"]
    except Exception as e:  # Google slow or down, or an answer that isn't the JSON asked for
        return plain, [f"Gemini failed ({type(e).__name__}: {str(e)[:120]}): all code lines"]
    if len(lines) != len(given):
        return plain, [f"Gemini wrote {len(lines)} lines for {len(given)} facts: all code lines"]
    problems = [f"line {i}: {p}" for i, (line, fact) in enumerate(zip(lines, given), 1) if (p := check(line, fact))]
    if problems:
        return plain, [f"Gemini: {took:.1f} s", *problems, "so all code lines"]
    return [line.strip() for line in lines], [f"Gemini: {took:.1f} s, all lines checked"]


def write(numbers: dict, ai: bool = True) -> dict:
    """Adds the message to the day's numbers: "message", "message_lines" (the change lines alone, for the
    WhatsApp template) and "message_notes" (who wrote the lines, and why the code did if it did).
    ai=False: only the code lines, no Gemini call."""
    shown = numbers["flags"][:MAX_LINES]
    lines, notes = ai_lines(shown) if shown and ai else ([describe(f) for f in shown], [])
    numbers["message"] = message(numbers, lines)
    numbers["message_lines"] = lines
    numbers["message_notes"] = notes
    return numbers


def main():
    parser = argparse.ArgumentParser(description="The daily WhatsApp message for one day.")
    parser.add_argument("--day", type=datetime.date.fromisoformat,
                        default=datetime.date.today() - datetime.timedelta(days=1), help="default: yesterday")
    parser.add_argument("--no-ai", action="store_true", help="only the code lines, no Gemini call")
    parser.add_argument("--reports", type=Path, default=Path("reports/daily"), help="where the day JSON files are")
    args = parser.parse_args()
    with connect() as conn:
        numbers = write(flagged_day(args.day, args.reports, conn), ai=not args.no_ai)
    notes = numbers["message_notes"]
    save(args.reports, numbers)
    print(numbers["message"])
    if notes:
        print("\n(" + "; ".join(notes) + ")")


if __name__ == "__main__":
    main()
