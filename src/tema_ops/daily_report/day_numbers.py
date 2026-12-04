"""The numbers of the daily report: one day of store (IncoPOS) and Wolt sales, each next to its normal.
Writes them as one JSON; the PDF template and the AI only show or quote these numbers.

Rules (agreed for Nino's daily report, December 2026):
- A day is a calendar day, 00:00 -> 24:00 (Tbilisi time, like everything in the database).
- Normal = the average of the same weekday in the 4 weeks before. For each branch, a day it had no
  receipts (closed) or its first day (it opened that day, so only part of a day) is not a normal day,
  so a 0 doesn't pull the average down. Wolt: the same with orders and the first Wolt day.
- Change = (day - normal) / normal × 100. None when there is nothing to compare with.
- A branch is new when its first receipt is less than 2 months before the day. If there is one,
  every total comes twice: all branches, and without the new ones (like with like).
- A total gets a normal and a change only if every branch in it has a normal.
- Empty hours: an hour with no receipts at a branch that normally has 3 or more receipts then.
  Missing: a branch with no receipts (or no Wolt orders) at all that day, although it normally has some.
- Store and Wolt are separate sales: Wolt orders are not rung up in IncoPOS.
- The first receipt is the opening day for the new-branch rule. (ლისი's IncoPOS starts in August 2024,
  a year after it opened, so reports before October 2024 would call it new.)

It only reads, as the read-only database user (AI_DATABASE_URL).

Usage:
  uv run python src/tema_ops/daily_report/day_numbers.py                        (yesterday, prints the JSON)
  uv run python src/tema_ops/daily_report/day_numbers.py --day 2026-11-30 --out reports/daily
"""
import argparse
import calendar
import datetime
import json
import os
from collections import defaultdict
from pathlib import Path

import psycopg
from dotenv import find_dotenv, load_dotenv

WEEKS = 4             # normal = the same weekday in this many weeks before
NEW_MONTHS = 2        # a branch younger than this gets the second total (without it)
GAP_MIN_RECEIPTS = 3  # an empty hour counts only if the branch normally has this many receipts then


def normal_days(day: datetime.date) -> list:
    """The same weekday in the 4 weeks before, oldest first."""
    return [day - datetime.timedelta(weeks=k) for k in range(WEEKS, 0, -1)]


def months_before(day: datetime.date, months: int) -> datetime.date:
    """2026-11-30, 2 -> 2026-09-30. A shorter month gives its last day: 2026-04-30, 2 -> 2026-02-28."""
    month = day.month - months
    year = day.year + (month - 1) // 12
    month = (month - 1) % 12 + 1
    return day.replace(year=year, month=month, day=min(day.day, calendar.monthrange(year, month)[1]))


def compare(today: float, normal_values: list) -> dict:
    """The day next to the average of its normal days."""
    normal = sum(normal_values) / len(normal_values) if normal_values else None
    return {"today": today, "normal": normal, "change": change(today, normal)}


def change(today: float, normal: float | None) -> float | None:
    return (today - normal) / normal * 100 if normal else None


def ratio(top: dict, bottom: dict) -> dict:
    """E.g. the average receipt = revenue ÷ receipts, for the day and for normal."""
    today = top["today"] / bottom["today"] if bottom["today"] else None
    normal = top["normal"] / bottom["normal"] if top["normal"] is not None and bottom["normal"] else None
    return {"today": today, "normal": normal, "change": change(today, normal) if today is not None else None}


def total(stats: list) -> dict:
    """Adds up the branches' comparisons. A normal only if every branch has one (like with like)."""
    today = sum(s["today"] for s in stats)
    if not stats or any(s["normal"] is None for s in stats):
        return {"today": today, "normal": None, "change": None}
    normal = sum(s["normal"] for s in stats)
    return {"today": today, "normal": normal, "change": change(today, normal)}


def combined(numbers: dict) -> dict:
    """The whole revenue: store + Wolt added up (Wolt orders are not rung up in IncoPOS, so nothing counts
    twice; the owner's "total", 4 Dec 2026): the revenue, and the receipts = store receipts + Wolt orders.
    {"total": {"revenue": …, "receipts": …}, "total_without_new": … or None}.
    Without any Wolt data (before Aug 2026): the store alone."""
    wolt = bool(numbers["wolt"]["branches"])
    out = {}
    for suffix in ("total", "total_without_new"):
        store, w = numbers["store"].get(suffix), numbers["wolt"].get(suffix)
        if store is None or (wolt and w is None):
            out[suffix] = None
            continue
        out[suffix] = {"revenue": total([store["revenue"]] + ([w["revenue"]] if wolt else [])),
                       "receipts": total([store["receipts"]] + ([w["orders"]] if wolt else []))}
    return out


def empty_hours(branch: str, today: dict, normal: dict) -> list:
    """Runs of hours with no receipts that normally have some: [{branch, from, to, normal_receipts}].
    today = {hour: receipts}, normal = {hour: average receipts}. `to` is the hour the run ends (21 = 21:00)."""
    gaps = []
    for hour in range(24):
        if today.get(hour, 0) == 0 and normal.get(hour, 0) >= GAP_MIN_RECEIPTS:
            if gaps and gaps[-1]["to"] == hour:
                gaps[-1]["to"] = hour + 1
                gaps[-1]["normal_receipts"] += normal[hour]
            else:
                gaps.append({"branch": branch, "from": hour, "to": hour + 1, "normal_receipts": normal[hour]})
    return gaps


def compute(raw: dict, day: datetime.date, normal: list | None = None) -> dict:
    """The report's numbers from the database rows that fetch() read. No database here, so it can be tested.
    normal = the keys to compare with (default: the same weekday in the 4 weeks before). periods.py uses this
    with a week's or a month's first day as the key."""
    days = normal if normal is not None else normal_days(day)
    out = {"day": str(day), "normal_days": [str(d) for d in days], "branches": {}, "new_branches": [],
           "store": {"branches": {}}, "wolt": {"branches": {}, "bad_ratings": []},
           "products": [], "gaps": [], "missing": []}
    store_days, new = {}, set()
    for b, name in raw["branches"].items():
        first, first_wolt = raw["first_store"].get(b), raw["first_wolt"].get(b)
        has_store, has_wolt = first is not None and first <= day, first_wolt is not None and first_wolt <= day
        if not has_store and not has_wolt:
            continue  # no data yet (e.g. a branch without an IncoPOS key)
        sdays = [d for d in days if has_store and d > first and raw["receipts"].get((b, d), 0) > 0]
        wdays = [d for d in days if has_wolt and d > first_wolt and raw["wolt"].get((b, d), (0,))[0] > 0]
        is_new = has_store and first > months_before(day, NEW_MONTHS)
        out["branches"][name] = {"id": b, "first_store": str(first) if first else None,
                                 "first_wolt": str(first_wolt) if first_wolt else None, "new": is_new,
                                 "store_normal_days": [str(d) for d in sdays],
                                 "wolt_normal_days": [str(d) for d in wdays]}
        if is_new:
            new.add(name)
            out["new_branches"].append(name)
        if has_store:
            store_days[b] = sdays
            revenue = compare(raw["revenue"].get((b, day), 0.0), [raw["revenue"][(b, d)] for d in sdays])
            receipts = compare(raw["receipts"].get((b, day), 0), [raw["receipts"][(b, d)] for d in sdays])
            out["store"]["branches"][name] = {"revenue": revenue, "receipts": receipts,
                                              "avg_receipt": ratio(revenue, receipts)}
            if receipts["today"] == 0 and sdays:
                out["missing"].append({"branch": name, "source": "store"})
            elif sdays:
                hours = {h: n for (bb, d, h), n in raw["hours"].items() if bb == b and d == day}
                normal = defaultdict(float)
                for (bb, d, h), n in raw["hours"].items():
                    if bb == b and d in sdays:
                        normal[h] += n / len(sdays)
                out["gaps"] += empty_hours(name, hours, normal)
        if has_wolt:
            t = raw["wolt"].get((b, day), (0, 0.0, 0, 0))
            orders = compare(t[0], [raw["wolt"][(b, d)][0] for d in wdays])
            out["wolt"]["branches"][name] = {"orders": orders,
                                             "revenue": compare(t[1], [raw["wolt"][(b, d)][1] for d in wdays]),
                                             "good": t[2], "bad": t[3]}
            if orders["today"] == 0 and wdays:
                out["missing"].append({"branch": name, "source": "wolt"})

    def brand(name: str, stat: dict) -> dict:
        """In the all-branches total, a new branch with nothing to compare counts as 0 before: the total then
        shows how much Tema as a whole grew (the owner's choice, 3 Dec 2026). total_without_new stays
        like with like."""
        return {**stat, "normal": 0.0} if name in new and stat["normal"] is None else stat

    def both_totals(section: dict, keys: list, extra=None):
        for suffix, names in (("total", list(section["branches"])),
                              ("total_without_new", [n for n in section["branches"] if n not in new])):
            if suffix == "total_without_new" and not new:
                section[suffix] = None
                continue
            rows = [section["branches"][n] for n in names]
            section[suffix] = {k: total([brand(n, section["branches"][n][k]) if suffix == "total"
                                         else section["branches"][n][k] for n in names]) for k in keys}
            if extra:
                extra(section[suffix], rows)

    both_totals(out["store"], ["revenue", "receipts"],
                lambda t, rows: t.update(avg_receipt=ratio(t["revenue"], t["receipts"])))
    both_totals(out["wolt"], ["orders", "revenue"],
                lambda t, rows: t.update(good=sum(r["good"] for r in rows), bad=sum(r["bad"] for r in rows)))
    # tags = what the customer said the rating is about (FLAVOUR, TEXTURE, PORTION_SIZE, APPEARANCE,
    # PACKAGING); COMMENT only says there is a comment, which is shown anyway
    out["wolt"]["bad_ratings"] = [{"branch": raw["branches"][b], "time": time, "rating": rating, "comment": comment,
                                   "tags": [t for t in tags if t != "COMMENT"]}
                                  for b, time, rating, comment, tags in raw["bad_ratings"]]

    names = {name for (_, _, name) in raw["units"]}
    for product in names:
        branches = {}
        for b, sdays in store_days.items():
            today = raw["units"].get((b, day, product), 0.0)
            values = [raw["units"].get((b, d, product), 0.0) for d in sdays]
            if today or any(values):
                branches[raw["branches"][b]] = compare(today, values)
        if not branches:
            continue
        groups = raw["groups"].get(product, {"—": 1})
        # the average price over the 5 days, to weigh a change in units in ₾
        units = sum(n for (_, _, name), n in raw["units"].items() if name == product)
        paid = sum(v for (_, _, name), v in raw.get("product_revenue", {}).items() if name == product)
        out["products"].append({
            "name": product, "group": max(groups, key=groups.get), "price": paid / units if units else None,
            "branches": branches,
            "total": total([brand(n, s) for n, s in branches.items()]),
            "total_without_new": total([s for n, s in branches.items() if n not in new]) if new else None})
    out["products"].sort(key=lambda p: (-p["total"]["today"], p["name"]))
    return out


def fetch(conn, day: datetime.date) -> dict:
    """Reads the rows compute() needs: the day and its normal days, plus each branch's first day."""
    days = [*normal_days(day), day]
    params = {"start": days[0], "end": day + datetime.timedelta(days=1), "days": days, "day": day}

    def rows(sql):
        return conn.execute(sql, params).fetchall()

    raw = {"branches": dict(rows("SELECT id, name FROM branches ORDER BY id")),
           "first_store": dict(rows("SELECT branch_id, min(paid_at)::date FROM incopos.sales "
                                    "WHERE paid_at < %(end)s GROUP BY 1")),
           "first_wolt": dict(rows("SELECT v.branch_id, min(o.received_at)::date FROM wolt.orders o "
                                   "JOIN wolt.venues v ON v.id = o.venue_id WHERE o.received_at < %(end)s GROUP BY 1")),
           "units": {}, "product_revenue": {}, "groups": defaultdict(lambda: defaultdict(float))}
    # the range lets Postgres use the (branch_id, paid_at) index; the list keeps only the 5 days
    sales = "s.paid_at >= %(start)s AND s.paid_at < %(end)s AND s.paid_at::date = ANY(%(days)s)"
    raw["receipts"] = {(b, d): n for b, d, n in rows(
        f"SELECT s.branch_id, s.paid_at::date, count(*) FROM incopos.sales s WHERE {sales} GROUP BY 1, 2")}
    raw["revenue"] = {(b, d): float(v) for b, d, v in rows(
        "SELECT s.branch_id, s.paid_at::date, sum(l.quantity * l.price) FROM incopos.sale_lines l "
        f"JOIN incopos.sales s ON s.branch_id = l.branch_id AND s.id = l.sale_id WHERE {sales} GROUP BY 1, 2")}
    raw["hours"] = {(b, d, h): n for b, d, h, n in rows(
        "SELECT s.branch_id, s.paid_at::date, extract(hour FROM s.paid_at)::int, count(*) FROM incopos.sales s "
        f"WHERE {sales} GROUP BY 1, 2, 3")}
    for b, d, name, group, n, paid in rows(
            "SELECT s.branch_id, s.paid_at::date, coalesce(p.name, i.name), coalesce(g.name, '—'), sum(l.quantity), "
            "sum(l.quantity * l.price) "
            "FROM incopos.sale_lines l JOIN incopos.sales s ON s.branch_id = l.branch_id AND s.id = l.sale_id "
            "JOIN incopos.items i ON i.branch_id = l.branch_id AND i.id = l.item_id "
            "LEFT JOIN products p ON p.id = i.product_id "
            "LEFT JOIN incopos.item_groups g ON g.branch_id = i.branch_id AND g.id = i.group_id "
            f"WHERE {sales} GROUP BY 1, 2, 3, 4"):
        raw["units"][(b, d, name)] = raw["units"].get((b, d, name), 0.0) + float(n)
        raw["product_revenue"][(b, d, name)] = raw["product_revenue"].get((b, d, name), 0.0) + float(paid)
        raw["groups"][name][group] += float(n)
    wolt = "o.status = 'DELIVERED' AND o.received_at >= %(start)s AND o.received_at < %(end)s " \
           "AND o.received_at::date = ANY(%(days)s)"
    raw["wolt"] = {(b, d): (n, float(g), good, bad) for b, d, n, g, good, bad in rows(
        "SELECT v.branch_id, o.received_at::date, count(*), sum(o.total_gross), "
        "count(*) FILTER (WHERE o.rating >= 4), count(*) FILTER (WHERE o.rating <= 3) "
        f"FROM wolt.orders o JOIN wolt.venues v ON v.id = o.venue_id WHERE {wolt} GROUP BY 1, 2")}
    raw["bad_ratings"] = rows(
        "SELECT v.branch_id, to_char(o.received_at, 'HH24:MI'), o.rating, coalesce(o.review_comment, ''), "
        "coalesce(o.raw->'review_attributions', '[]'::jsonb) "
        "FROM wolt.orders o JOIN wolt.venues v ON v.id = o.venue_id WHERE o.status = 'DELIVERED' "
        "AND o.received_at >= %(day)s AND o.received_at < %(end)s AND o.rating <= 3 ORDER BY o.received_at")
    return raw


def main():
    parser = argparse.ArgumentParser(description="The daily report's numbers for one day, as JSON.")
    parser.add_argument("--day", type=datetime.date.fromisoformat,
                        default=datetime.date.today() - datetime.timedelta(days=1), help="default: yesterday")
    parser.add_argument("--out", type=Path, help="a folder: writes <day>.json there instead of printing it")
    args = parser.parse_args()
    load_dotenv(find_dotenv(usecwd=True))
    with psycopg.connect(os.environ["AI_DATABASE_URL"]) as conn:  # the read-only user
        numbers = compute(fetch(conn, args.day), args.day)
    text = json.dumps(numbers, ensure_ascii=False, indent=1)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / f"{args.day}.json").write_text(text, encoding="utf-8")
        print(f"wrote {args.out / f'{args.day}.json'}")
    else:
        print(text)


if __name__ == "__main__":
    main()
