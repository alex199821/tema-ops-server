"""Step 4 of the daily report: the PDF attached to Nino's WhatsApp message, in the Figma design
("Tema design system" → "Direction 1: Night poster" → Daily report / A4 / 1-3).

It only shows numbers that day_numbers.py and flags.py worked out: code formats every number, no AI.
- Page 1: what changed (the same flags as the message, with exact numbers), store, Wolt, bad reviews.
- Page 2: Tema's food and coffee. Page 3: Tema's drinks and the bought-in drinks.
  A product gets a table row if it normally sells more than 10 a day; the rest go on one line under it.
- DARK = False gives the white pages (the owner's choice, 4 Dec 2026), True the black ones (or --dark).

WeasyPrint turns the HTML template (assets/daily.html) into the PDF. It needs Pango on the machine
(Homebrew on a Mac, apt on the server). The fonts are in fonts/ (Archivo, Bowlby One, Noto Sans Georgian).

Usage (from the saved day file, no database, no AI):
  uv run python src/tema_ops/daily_report/pdf.py --day 2026-11-30            (reports/daily/2026-11-30.pdf)
  uv run python src/tema_ops/daily_report/pdf.py --day 2026-11-30 --dark
"""
import argparse
import datetime
import json
import math
import os
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from tema_ops.daily_report.day_numbers import combined
from tema_ops.daily_report.flags import MAX_LINES, OWN_NAMES, without
from tema_ops.daily_report.text import MONTHS, WEEKDAYS, date_range

DARK = False  # False: white pages (the default since 4 Dec 2026); True: black pages

HERE = Path(__file__).parent
TABLE_MIN = 10  # a product gets a table row if it normally sells more than this a day

COLORS = {  # the Figma variables (Color/...) in the Black and White modes
    True: {"page": "#181717", "surface": "#252323", "text": "#FFFFFF", "secondary": "#8E8989",
           "border": "#3D3A3A", "up": "#84987F", "down": "#C8623A", "flat": "#8E8989", "warning": "#F2A91F"},
    False: {"page": "#FFFFFF", "surface": "#F3F1F0", "text": "#181717", "secondary": "#5E5959",
            "border": "#DAD6D5", "up": "#4E6649", "down": "#A8461F", "flat": "#5E5959", "warning": "#8A6416"},
}
RIDGE = "#DA3533"  # the logo's red ridge, the same on black and white

# the product sections: (page, title, which products)
SECTIONS = [
    (2, "მზა პროდუქცია", lambda p: p["group"] in ("მზა პროდუქცია", "სენდვიჩები")),
    (2, "ყავა", lambda p: p["group"] == "ყავა"),
    (3, "თემას სასმელები", lambda p: p["name"] in OWN_NAMES),
    (3, "ნაყიდი სასმელები", lambda p: p["name"] not in OWN_NAMES
     and p["group"] in ("გამაგრილებელი სასმელები", "ცივი სასმელები", "ალკო", "რედბული")),
]
BOUGHT_NOTE = "მხოლოდ ცნობისთვის: თემას პროდუქცია არ არის და შეტყობინებაში არ შედის."
# The old Dolabauri branch is not in IncoPOS yet; remove this line once its data is loaded.
OLD_DOLABAURI_NOTE = "ძველი დოლაბაური: IncoPOS-ის მონაცემები ჯერ არ არის."

WEEKDAYS_OF = ["ორშაბათის", "სამშაბათის", "ოთხშაბათის", "ხუთშაბათის", "პარასკევის", "შაბათის", "კვირის"]
MONTHS_ON = ["იანვარს", "თებერვალს", "მარტს", "აპრილს", "მაისს", "ივნისს", "ივლისს", "აგვისტოს", "სექტემბერს",
             "ოქტომბერს", "ნოემბერს", "დეკემბერს"]  # "2 ნოემბერს გაიხსნა"
MONTHS_FROM = ["იანვრიდან", "თებერვლიდან", "მარტიდან", "აპრილიდან", "მაისიდან", "ივნისიდან", "ივლისიდან",
               "აგვისტოდან", "სექტემბრიდან", "ოქტომბრიდან", "ნოემბრიდან", "დეკემბრიდან"]  # "11 ნოემბრიდან"
TAGS = {"FLAVOUR": "გემო", "TEXTURE": "კონსისტენცია", "PORTION_SIZE": "პორციის ზომა", "APPEARANCE": "გარეგნობა",
        "PACKAGING": "შეფუთვა"}  # Wolt's review tags

ICONS = {  # Figma icon/arrow-up, icon/arrow-down, icon/minus (24 × 24, drawn at 7 pt)
    "Up": '<path d="M12 20V5M18 11L12 5L6 11"/>',
    "Down": '<path d="M12 4V19M18 13L12 19L6 13"/>',
    "Flat": '<path d="M5 12H19"/>',
}
STAR = ('<svg class="star" viewBox="0 0 24 24"><path fill="{c}" d="M12 2l2.9 6.6 7.1.6-5.4 4.7 1.6 7L12 17.3'
        ' 5.8 21l1.6-7L2 9.2l7.1-.6z"/></svg>')  # ★ is in none of the fonts


# --- numbers (docs/report-style.md, section 4) ---

def rounded(x: float, places: int = 0) -> Decimal:
    return Decimal(str(x)).quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)


def count(x: float) -> str:
    """1240 -> "1 240" """
    return f"{int(rounded(x)):,}".replace(",", " ")


def money(x: float) -> str:
    return count(x) + " ₾"


def average(x: float) -> str:
    return f"{rounded(x, 2)} ₾"


def change(c: float | None) -> dict | None:
    """−8.43 -> {"text": "−8.4%", "dir": "Down"}; under 1% either way is flat; None = nothing to compare with."""
    if c is None:
        return None
    v = rounded(c, 1)
    if v == 0:
        return {"text": "0.0%", "dir": "Flat"}
    return {"text": ("+" if v > 0 else "−") + f"{abs(v)}%", "dir": "Flat" if abs(c) < 1 else ("Up" if c > 0 else "Down")}


def date_text(day: datetime.date) -> str:
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def capitals(text: str) -> str:
    """Georgian letters to Mtavruli (ა -> Ა), as in the Figma title."""
    return "".join(chr(ord(c) + 0xBC0) if "ა" <= c <= "ჺ" else c for c in text)


def days_text(days: list) -> str:
    """[2, 9, 16, 23 Nov 2026] -> "2, 9, 16, 23 ნოემბერი 2026"; months and years only where they change."""
    parts, group = [], []
    for i, d in enumerate(days):
        group.append(str(d.day))
        last = i == len(days) - 1
        if last or (days[i + 1].month, days[i + 1].year) != (d.month, d.year):
            year = f" {d.year}" if last or days[i + 1].year != d.year else ""
            parts.append(f"{', '.join(group)} {MONTHS[d.month - 1]}{year}")
            group = []
    return ", ".join(parts)


# --- page 1 ---

def segments(text: str, *percents: str) -> list:
    """A line as [(text, None), ("−27.5%", "down"), ...]: the % parts get their colour."""
    out, rest = [], text
    for p in percents:
        if p and p in rest:
            before, rest = rest.split(p, 1)
            out += [(before, None), (p, {"Up": "up", "Down": "down", "Flat": "flat"}[change_dir(p)])]
    return out + [(rest, None)]


def change_dir(text: str) -> str:
    return "Flat" if text.startswith("0.0") else ("Up" if text.startswith("+") else "Down")


def where_text(where) -> str:
    return "ყველა ფილიალი" if where == "all" else ", ".join(where)


def flag_line(flag: dict, numbers: dict) -> dict:
    """One "what changed" line of the PDF, with its exact numbers (the message has the short version)."""
    kind, branch = flag["kind"], flag.get("branch")
    if kind == "missing":
        what = "არცერთი ჩეკი" if flag["source"] == "store" else "არცერთი Wolt შეკვეთა"
        return {"warning": True, "parts": [(f"{branch}: მთელი დღე {what} — დაკეტილი იყო ან მონაცემები არ მოვიდა.", None)]}
    if kind == "closed":
        hours = ", ".join(f"{a:02d}:00–{b:02d}:00" for a, b in flag["hours"])
        text, shown = f"{branch}: {hours} ფილიალი არ მუშაობდა", []
        also = []
        if flag["change"] is not None:
            s, p = numbers["store"]["branches"][branch]["revenue"], change(flag["change"])["text"]
            also.append(f"გაყიდვები {p} ({money(s['today'])}, ჩვეულებრივ: {money(s['normal'])})")
            shown.append(p)
        if flag.get("wolt_change") is not None:
            w, p = numbers["wolt"]["branches"][branch]["orders"], change(flag["wolt_change"])["text"]
            also.append(f"Wolt შეკვეთები {p} ({count(w['today'])}, ჩვეულებრივ: {count(w['normal'])})")
            shown.append(p)
        text += (" — " + ", ".join(also) if also else "") + "."
        return {"warning": True, "parts": segments(text, *shown)}
    if kind == "total":
        p = change(flag["change"])["text"]
        whose = f", {without(flag['without'])}" if flag["without"] else ""
        text = (f"სულ, ფილიალები + Wolt{whose}: შემოსავალი {p} — {money(flag['today'])} "
                f"(ჩვეულებრივ: {money(flag['normal'])}).")
    elif kind == "store":
        s, p = numbers["store"]["branches"][branch]["revenue"], change(flag["change"])["text"]
        text = f"{branch}: გაყიდვები {p} — {money(s['today'])} (ჩვეულებრივ: {money(s['normal'])})."
    elif kind == "wolt":
        p = change(flag["change"])["text"]
        text = f"{branch}: Wolt შეკვეთები {p} — {count(flag['today'])} (ჩვეულებრივ: {count(flag['normal'])})."
    elif kind == "product":
        p = change(flag["change"])["text"]
        text = (f"{where_text(flag['where'])}: {flag['product']} {p} — {count(flag['today'])} ცალი "
                f"(ჩვეულებრივ: {count(flag['normal'])}).")
    else:  # zero
        p = None
        text = f"{branch}: {flag['product']} არცერთი არ გაიყიდა (ჩვეულებრივ: {count(flag['normal'])})."
    return {"warning": False, "parts": segments(text, p)}


def branch_order(numbers: dict) -> list:
    return sorted(numbers["branches"], key=lambda b: numbers["branches"][b]["id"])


def label(branch: str, numbers: dict) -> str:
    return f"{branch} (ახალი)" if branch in numbers["new_branches"] else branch


def without_text(numbers: dict) -> str:
    """"ივერთუბნის გარეშე" (one new branch) or "ახალი ფილიალების გარეშე"."""
    return without(numbers["new_branches"])


def stat(name: str, key: str, fmt, part: dict, numbers: dict) -> dict:
    all_, old = part["total"][key], (part["total_without_new"] or {}).get(key)
    return {"label": name, "value": fmt(all_["today"]), "change": change(all_["change"]),
            "caption": f"(ჩვეულებრივ: {fmt(all_['normal'])})" if all_["normal"] is not None else "",
            "second": {"label": without_text(numbers) + ":", "value": fmt(old["today"]), "change": change(old["change"])}
            if old else None}


def table_rows(part: dict, numbers: dict, cells) -> list:
    rows = [{"cells": [label(b, numbers)] + cells(part["branches"][b])}
            for b in branch_order(numbers) if b in part["branches"]]
    rows.append({"total": True, "first_total": True, "cells": ["სულ, ყველა ფილიალი"] + cells(part["total"])})
    if numbers["new_branches"]:
        rows.append({"total": True, "cells": [f"სულ, {without_text(numbers)}"] + cells(part["total_without_new"])})
    return rows


def store_cells(x: dict) -> list:
    return [money(x["revenue"]["today"]), change(x["revenue"]["change"]), count(x["receipts"]["today"]),
            change(x["receipts"]["change"]), average(x["avg_receipt"]["today"])]


def wolt_cells(x: dict) -> list:
    return [money(x["revenue"]["today"]), change(x["revenue"]["change"]), count(x["orders"]["today"]),
            change(x["orders"]["change"]), f"{x['good']} / {x['bad']}"]


def shift_cells(x: dict) -> list:
    return [money(x["day"]["today"]), change(x["day"]["change"]), money(x["night"]["today"]),
            change(x["night"]["change"])]


def new_branch_note(numbers: dict) -> str:
    parts = []
    for b in numbers["new_branches"]:
        info = numbers["branches"][b]
        opened = datetime.date.fromisoformat(info["first_store"])
        text = f"{b} {opened.day} {MONTHS_ON[opened.month - 1]} გაიხსნა"
        if info.get("first_wolt"):
            w = datetime.date.fromisoformat(info["first_wolt"])
            text += f", Wolt-ზე {w.day} {MONTHS_FROM[w.month - 1]}აა"
        parts.append(text)
    if not parts:
        return OLD_DOLABAURI_NOTE
    together = "მასთან ერთად და მის გარეშე" if len(parts) == 1 else "მათთან ერთად და მათ გარეშე"
    note = f"{'; '.join(parts)} (2 თვეზე ნაკლები): ჯამები ნაჩვენებია {together}."
    fresh = [b for b in numbers["new_branches"]
             if numbers["store"]["branches"].get(b, {}).get("revenue", {}).get("normal", 0) is None]
    if fresh:
        note += f" „სულ, ყველა ფილიალი“ = თემას მთლიანი ზრდა: {', '.join(fresh)} შესადარებელ პერიოდში 0-ად ითვლება."
    return f"{note} {OLD_DOLABAURI_NOTE}"


CHART_W, CHART_H = 499, 100  # pt: the whole column
SMALL_H, SMALL_GAP = 64, 8     # pt: the small charts side by side, one per branch


def nice_ticks(low: float, high: float) -> list:
    """Round values between low and high for a small chart's grid, so you can read between which numbers the
    line moves: the roundest step that gives at least 2 of them (2 700–4 050 -> 3 000, 4 000)."""
    unit = 10 ** math.floor(math.log10(high - low))
    for step in (unit * k for k in (5, 2.5, 2, 1, 0.5, 0.25, 0.2, 0.1)):
        first = math.ceil(low / step) * step
        ticks = [first + i * step for i in range(int((high - first) / step + 1e-9) + 1)]
        if len(ticks) >= 2:
            return ticks
    return [low, high]


def line_chart(values: list, labels: list, c: dict, low: float, high: float, normal: float | None = None,
               width: float = CHART_W, height: float = CHART_H, fmt=lambda v: f"{v:.2f}", small: bool = False) -> str:
    """A number over the last periods as a line chart (inline SVG, no colour: the trend is what matters),
    from low to high. None = no number for that period (a branch not open yet): the line starts later.
    The last point = this period, bigger and with its value; the dashed line = the normal.
    small = one of several side by side: a grid at round values (nice_ticks, written like 30 000), no value
    labels (the first and last value go above the chart), only the first and last period labelled."""
    left, right, top, bottom = (30, 3, 5, 12) if small else (18, 18, 14, 14)  # 30: "140 000"; 18: "11.2026"
    w, h = width - left - right, height - top - bottom

    def at(v):
        return top + h - h * (v - low) / (high - low)

    xs = [left + (w * i / (len(values) - 1) if len(values) > 1 else w / 2) for i in range(len(values))]
    points = [(x, at(v), v) for x, v in zip(xs, values) if v is not None]
    font = 'font-family="Archivo, NotoGeo" font-size="7"'
    out = [f'<svg width="{width}pt" height="{height}pt" viewBox="0 0 {width} {height}">']
    for tick in nice_ticks(low, high) if small else (low, (low + high) / 2, high):  # recessive grid with values
        out.append(f'<line x1="{left}" x2="{left + w}" y1="{at(tick):.1f}" y2="{at(tick):.1f}" stroke="{c["border"]}" '
                   'stroke-width="0.5"/>')
        out.append(f'<text x="{left - 4}" y="{at(tick) + 2.5:.1f}" text-anchor="end" fill="{c["secondary"]}" '
                   f'font-family="Archivo, NotoGeo" font-size="{6.5 if small else 7}">'
                   f'{count(tick) if small else f"{tick:g}"}</text>')
    if normal is not None:
        out.append(f'<line x1="{left}" x2="{left + w}" y1="{at(normal):.1f}" y2="{at(normal):.1f}" '
                   f'stroke="{c["secondary"]}" stroke-width="1" stroke-dasharray="3 2"/>')
    out.append(f'<polyline points="{" ".join(f"{x:.1f},{y:.1f}" for x, y, _ in points)}" fill="none" '
               f'stroke="{c["text"]}" stroke-width="1.5" stroke-linejoin="round" stroke-linecap="round"/>')
    for i, (x, y, _) in enumerate(points):
        last = i == len(points) - 1
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{(2.5 if small else 3.5) if last else (1.5 if small else 2)}" '
                   f'fill="{c["text"]}" stroke="{c["page"]}" stroke-width="{1.5 if last else 0.75}"/>')
    for i, x in enumerate(xs):
        if small and 0 < i < len(xs) - 1:
            continue
        anchor = "middle" if not small else "start" if i == 0 else "end"
        out.append(f'<text x="{x:.1f}" y="{top + h + 10}" text-anchor="{anchor}" fill="{c["secondary"]}" {font}>'
                   f'{labels[i]}</text>')
    if not small:
        x, y, v = points[-1]
        above = min(y, at(normal) if normal is not None else y) - 6  # over the dashed line, not on it
        out.append(f'<text x="{x:.1f}" y="{above:.1f}" text-anchor="middle" fill="{c["text"]}" '
                   f'font-family="Archivo, NotoGeo" font-weight="800" font-size="8">{fmt(v)}</text>')
    return "".join(out) + "</svg>"


def trend_charts(numbers: dict, part: str, c: dict) -> dict | None:
    """The week's / month's small line charts over the last 8 periods (periods.trends): part = "total" (store
    + Wolt: all branches, and without the new ones), "store" or "wolt" (one chart per branch). One % scale
    in a row: each chart spans ± the same % around its own average, so the same slope is the same change
    everywhere (from 0, a −20% slide looked flat). A line with fewer than 2 periods is left out."""
    trend = numbers.get("trend")
    if not trend or not numbers.get("period"):
        return None
    week = numbers["period"]["kind"] == "week"
    labels = [f"{datetime.date.fromisoformat(s):{'%d.%m' if week else '%m.%Y'}}" for s in trend["periods"]]
    if part == "total":
        total = trend.get("total") or {}
        rows = [("სულ, ყველა ფილიალი", total.get("all"))]
        if total.get("without_new"):
            rows.append((f"სულ, {without_text(numbers)}", total["without_new"]))
    else:
        rows = [(label(b, numbers), trend[part][b]) for b in branch_order(numbers) if b in trend[part]]
    rows = [(name, values) for name, values in rows if values and sum(v is not None for v in values) >= 2]
    if not rows:
        return None
    width = round((CHART_W - SMALL_GAP * (len(rows) - 1)) / len(rows), 1)
    n, one = len(trend["periods"]), "კვირა" if week else "თვე"
    known = {b: [v for v in values if v is not None] for b, values in rows}
    mean = {b: sum(v) / len(v) for b, v in known.items()}
    spread = max(0.2, math.ceil(10 * max(abs(v / mean[b] - 1) for b in known for v in known[b])) / 10)
    what = {"total": "სულ შემოსავალი · ფილიალები + Wolt", "store": "შემოსავალი ადგილზე",
            "wolt": "Wolt-ის შემოსავალი"}[part]
    note = {"total": f"მასშტაბი: ±{spread:.0%} საშუალოდან."
                     + ("" if week else " თვეები გათანაბრებულია ამ თვის დღეების რაოდენობაზე."),
            "store": f"ყველა გრაფიკს ერთი მასშტაბი აქვს (±{spread:.0%} ფილიალის საშუალოდან): ერთნაირი დახრა = "
                     f"ერთნაირი ცვლილება. ფილიალი ჩანს პირველი სრული {one}დან.",
            "wolt": f"მასშტაბი: ±{spread:.0%} ფილიალის საშუალოდან."}[part]
    return {"title": f"{what}, ბოლო {n} {one}",
            "note": note,
            "charts": [{"name": b, "cell": width + (SMALL_GAP if i < len(rows) - 1 else 0),
                        "ends": f"{money(known[b][0])} → {money(known[b][-1])}",  # not "values": Jinja
                        # would read dict.values
                        "svg": line_chart(values, labels, c, mean[b] * (1 - spread), mean[b] * (1 + spread),
                                          width=width, height=SMALL_H, small=True)}
                       for i, (b, values) in enumerate(rows)]}


def ratings_chart(numbers: dict, c: dict) -> dict | None:
    """The week's / month's average Wolt rating over the last 8 periods (periods.ratings_trend), from 4★
    to 5★ (lower when a period falls under 4★)."""
    trend = numbers["wolt"].get("ratings") if numbers.get("period") else None
    rows = [r for r in (trend or {}).get("periods", []) if r["average"] is not None]
    if len(rows) < 2 or rows[-1] is not trend["periods"][-1]:
        return None
    week = numbers["period"]["kind"] == "week"
    labels = [f"{datetime.date.fromisoformat(r['start']):{'%d.%m' if week else '%m.%Y'}}" for r in rows]
    values, normal = [r["average"] for r in rows], trend["normal"]
    low = min(4, math.floor(2 * min(values + ([normal] if normal is not None else []))) / 2)
    one, of, by = ("კვირა", "კვირის", "კვირების") if week else ("თვე", "თვის", "თვეების")
    before = min(4, len(trend["periods"]) - 1)
    usual = f"ჩვეულებრივ: {normal:.2f}. " if normal is not None else ""
    return {"title": f"Wolt-ის საშუალო შეფასება {by} მიხედვით",
            "svg": line_chart(values, labels, c, low, 5, normal),
            "note": (f"{usual}ბოლო წერტილი — ეს {one}; წყვეტილი ხაზი — ჩვეულებრივ (წინა {before} {of} ყველა "
                     f"შეფასება ერთად). {one} ნაჩვენებია პირველი დღით.")}


def bad_review(r: dict) -> dict:
    comment = r["comment"].strip().replace("\n", " ")
    return {"where": f"{r['branch']} · {r['time']} · {r['rating']}",
            "after": f" — „{comment}“" if comment else " — კომენტარის გარეშე",
            "tags": [TAGS.get(t, t) for t in r.get("tags") or []]}


# --- pages 2 and 3 ---

def product_sections(numbers: dict) -> list:
    branches = branch_order(numbers)
    days = (numbers.get("period") or {}).get("days", 1)
    out = []
    for page, title, belongs in SECTIONS:
        items = sorted((p for p in numbers["products"] if belongs(p)), key=lambda p: (-p["total"]["today"], p["name"]))
        rows, rest = [], []
        for p in items:
            usual = sum(s["normal"] or 0 for s in p["branches"].values())  # the branches that have a normal
            if usual > TABLE_MIN * days:
                cells = []
                for b in branches + ["total"]:
                    x = p["total"] if b == "total" else p["branches"].get(b)
                    cells.append(None if x is None else {"num": count(x["today"]), "change": change(x["change"])})
                rows.append({"name": p["name"], "cells": cells})
            else:
                rest.append((p["name"], count(p["total"]["today"])))
        if rows or rest:
            out.append({"page": page, "title": title, "rows": rows, "rest": rest,
                        "note": BOUGHT_NOTE if title == "ნაყიდი სასმელები" else None})
    return out


# --- the whole report ---

def period_texts(numbers: dict) -> dict:
    """The words that depend on the period: a day (the daily report), a week or a month."""
    p = numbers.get("period")
    if not p:
        day = datetime.date.fromisoformat(numbers["day"])
        normal_days = [datetime.date.fromisoformat(d) for d in numbers["normal_days"]]
        of = WEEKDAYS_OF[day.weekday()]
        return {"name": "დღის რეპორტი", "date": date_text(day),
                "headline": capitals(f"{date_text(day)}, {WEEKDAYS[day.weekday()]}"),
                "compare": f"წინა {len(normal_days)} {of} საშუალოსთან ({days_text(normal_days)})",
                "products": f"წინა {len(normal_days)} {of} საშუალოსთან"}
    first, last = datetime.date.fromisoformat(p["start"]), datetime.date.fromisoformat(p["end"])
    before = [[datetime.date.fromisoformat(d) for d in pair] for pair in p["normal_periods"]]
    if p["kind"] == "week":
        when = date_range(first, last)
        return {"name": "კვირის რეპორტი", "date": when, "headline": capitals(when),
                "compare": f"წინა {len(before)} კვირის საშუალოსთან ({date_range(before[0][0], before[-1][1])})",
                "products": f"წინა {len(before)} კვირის საშუალოსთან"}
    when = f"{MONTHS[first.month - 1]} {first.year}"
    months = f"{MONTHS[before[0][0].month - 1]} – {MONTHS[before[-1][0].month - 1]} {before[-1][0].year}"
    return {"name": "თვის რეპორტი", "date": when, "headline": capitals(when),
            "compare": f"წინა {len(before)} თვის დღიურ საშუალოსთან ({months}); „ჩვეულებრივ“ = ამ სიგრძის ჩვეულებრივი თვე",
            "products": f"წინა {len(before)} თვის დღიურ საშუალოსთან"}


def context(numbers: dict, dark: bool = DARK) -> dict:
    t = period_texts(numbers)
    c = COLORS[dark]
    logo = (HERE / "assets" / "logo.svg").read_text(encoding="utf-8").replace("currentColor", c["text"])
    store, wolt = numbers["store"], numbers["wolt"]
    branches = branch_order(numbers)
    sections = product_sections(numbers)
    flags = numbers.get("flags", [])[:MAX_LINES]
    return {
        "c": c, "ridge": RIDGE, "logo": logo, "icons": ICONS, "star": STAR.format(c=c["text"]),
        "report_name": t["name"], "date": t["date"], "title": t["headline"],
        "compare_note": (f"% — შედარება {t['compare']}. "
                         "დახურული დღეები არ ითვლება. „—“ = შესადარებელი მონაცემი არ არის."),
        "lines": [flag_line(f, numbers) for f in flags],
        # the whole business in its own block, above the branches (layout A, the owner's choice 4 Dec 2026):
        # revenue and receipts, store + Wolt (Wolt orders count as receipts)
        "total": [stat("სულ შემოსავალი · ფილიალები + Wolt", "revenue", money, combined(numbers), numbers),
                  stat("სულ ჩეკები · ფილიალები + Wolt შეკვეთები", "receipts", count, combined(numbers), numbers)],
        "store_rows": table_rows(store, numbers, store_cells),
        "branch_note": new_branch_note(numbers),
        "shift_rows": table_rows(store["shifts"], numbers, shift_cells) if store.get("shifts") else [],
        "total_trend": trend_charts(numbers, "total", c),
        "store_trend": trend_charts(numbers, "store", c),
        "wolt_trend": trend_charts(numbers, "wolt", c),
        "wolt_rows": table_rows(wolt, numbers, wolt_cells) if wolt["branches"] else [],
        "ratings": ratings_chart(numbers, c),
        "bad_reviews": [bad_review(r) for r in wolt.get("bad_ratings", [])],
        "products_note": (f"ცალი. ცვლილება — {t['products']}. ცხრილშია პროდუქტი, "
                          f"რომელიც ჩვეულებრივ დღეში {TABLE_MIN}-ზე მეტს იყიდება; დანარჩენი — ცხრილის ქვემოთ, ერთ ხაზზე."),
        "product_heads": branches + ["ყველა"],
        "page2": [s for s in sections if s["page"] == 2],
        "page3": [s for s in sections if s["page"] == 3],
    }


def html(numbers: dict, dark: bool = DARK) -> str:
    env = Environment(loader=FileSystemLoader(HERE / "assets"), autoescape=select_autoescape(["html"]))
    env.filters["caps"] = capitals
    return env.get_template("daily.html").render(**context(numbers, dark))


def render(numbers: dict, out: Path, dark: bool = DARK) -> Path:
    """Writes the PDF to out and returns it."""
    if sys.platform == "darwin":  # Homebrew's Pango is not on the Mac's default library path
        os.environ.setdefault("DYLD_FALLBACK_LIBRARY_PATH", "/opt/homebrew/lib")
    from weasyprint import HTML  # loaded here: it needs the library path above
    out.parent.mkdir(parents=True, exist_ok=True)
    HTML(string=html(numbers, dark), base_url=str(HERE)).write_pdf(out)
    return out


def main():
    parser = argparse.ArgumentParser(description="The daily report PDF from a saved day file.")
    parser.add_argument("--day", type=datetime.date.fromisoformat,
                        default=datetime.date.today() - datetime.timedelta(days=1), help="default: yesterday")
    parser.add_argument("--reports", type=Path, default=Path("reports/daily"), help="where the day JSON files are")
    parser.add_argument("--dark", action="store_true", help="black pages instead of white")
    args = parser.parse_args()
    numbers = json.loads((args.reports / f"{args.day}.json").read_text(encoding="utf-8"))
    print(render(numbers, args.reports / f"{args.day}.pdf", dark=DARK or args.dark))


if __name__ == "__main__":
    main()
