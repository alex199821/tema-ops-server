"""The weekly and monthly reports' numbers: a week or a month next to the average of the 4 before it.
The same report as the daily one (day_numbers.py does the comparing), only the period is longer.

Rules (agreed 3 Dec 2026, to test; may change):
- A week runs Monday to Sunday; it is compared with the 4 weeks before.
- A month is compared with the 4 months before, per day: each earlier month is scaled to this month's
  number of days, so a 28-day February isn't −10% only for being short. The "normal" shown is then
  "a usual month of this length".
- A branch's first period (it opened during it) and a period without any receipts are not normal periods.
- Flags: weekly 5%, monthly 3% for sales, Wolt and products; the daily minimum units / orders times the
  number of days. No "only news" rule and no empty hours (those are for days).
- Wolt ratings (4 Dec 2026, the owner: the counts alone show no trend): the average rating (1–5★) per
  period for the last 8 periods (the PDF's line chart), and its normal = all the ratings of the 4 periods
  before. An average, not counts: counts grow with the number of orders. Periods before Wolt's first
  order are left out.
- Day and night (4 Dec 2026, the owner): each branch's store revenue in the day shift (09:00–21:00) and the
  night shift (21:00–09:00, the branches' shifts and SMS cash reports run 9 to 9), next to its normal like
  the branch's revenue. A night slipping while the day holds is invisible in the branch's total.
- Trend (4 Dec 2026, the owner): the total revenue (store + Wolt, all branches and without the new ones) and
  each branch's store and Wolt revenue in the last 8 periods (the PDF's small line charts): a slow slide is
  small against each period's normal, but plain on a line. A period the branch wasn't open for the whole of
  is left out (the total: a period before the Wolt data); months are scaled to this month's length.

Usage (prints the numbers' JSON; run.py --period week|month makes the whole report):
  uv run python src/tema_ops/daily_report/periods.py --period week --start 2026-11-23
"""
import argparse
import datetime
import json
from collections import defaultdict

from tema_ops.daily_report.day_numbers import compare, compute, total
from tema_ops.daily_report.flags import PRODUCT_MIN_UNITS, SOLD_ZERO_MIN, WOLT_MIN_ORDERS, connect, find

PERIODS = 4  # compared with this many periods before
TREND = 8    # periods in the line charts (ratings, trend)
DAY_FROM, NIGHT_FROM = 9, 21  # the shifts: day 09:00–21:00, night 21:00–09:00
CUTOFF = {"week": 5, "month": 3}  # % for sales, Wolt orders and products


def month_start(day: datetime.date, back: int = 0) -> datetime.date:
    month = day.month - back
    return datetime.date(day.year + (month - 1) // 12, (month - 1) % 12 + 1, 1)


def spans(kind: str, start: datetime.date, n: int) -> list:
    """The last n periods up to this one, oldest first, as (first day, day after the last)."""
    if kind == "week":
        return [(start - datetime.timedelta(weeks=k), start - datetime.timedelta(weeks=k - 1)) for k in range(n - 1, -1, -1)]
    return [(month_start(start, k), month_start(start, k - 1)) for k in range(n - 1, -1, -1)]


def bounds(kind: str, start: datetime.date) -> list:
    """The 4 earlier periods and this one."""
    return spans(kind, start, PERIODS + 1)


def last_complete(kind: str, today: datetime.date) -> datetime.date:
    """The first day of the last week (Mon–Sun) or month that has ended."""
    if kind == "week":
        return today - datetime.timedelta(days=today.weekday() + 7)
    return month_start(today, 1)


def rules(kind: str, days: int) -> dict:
    cut = CUTOFF[kind]
    return {"total": cut, "store": cut, "wolt": cut, "wolt_min_orders": WOLT_MIN_ORDERS * days, "product": cut,
            "product_min_units": PRODUCT_MIN_UNITS * days, "sold_zero_min": SOLD_ZERO_MIN * days}


def fetch(conn, first: datetime.date, end: datetime.date, current: datetime.date) -> dict:
    """The rows per branch and day from first to end (bad ratings only from current on)."""
    params = {"start": first, "end": end, "current": current}

    def rows(sql):
        return conn.execute(sql, params).fetchall()

    sales = "s.paid_at >= %(start)s AND s.paid_at < %(end)s"
    raw = {"branches": dict(rows("SELECT id, name FROM branches ORDER BY id")),
           "first_store": dict(rows("SELECT branch_id, min(paid_at)::date FROM incopos.sales "
                                    "WHERE paid_at < %(end)s GROUP BY 1")),
           "first_wolt": dict(rows("SELECT v.branch_id, min(o.received_at)::date FROM wolt.orders o "
                                   "JOIN wolt.venues v ON v.id = o.venue_id WHERE o.received_at < %(end)s GROUP BY 1")),
           "receipts": {(b, d): n for b, d, n in rows(
               f"SELECT s.branch_id, s.paid_at::date, count(*) FROM incopos.sales s WHERE {sales} GROUP BY 1, 2")},
           "revenue": {(b, d): float(v) for b, d, v in rows(
               "SELECT s.branch_id, s.paid_at::date, sum(l.quantity * l.price) FROM incopos.sale_lines l "
               f"JOIN incopos.sales s ON s.branch_id = l.branch_id AND s.id = l.sale_id WHERE {sales} GROUP BY 1, 2")},
           "lines": rows(
               "SELECT s.branch_id, s.paid_at::date, coalesce(p.name, i.name), coalesce(g.name, '—'), sum(l.quantity), "
               "sum(l.quantity * l.price) "
               "FROM incopos.sale_lines l JOIN incopos.sales s ON s.branch_id = l.branch_id AND s.id = l.sale_id "
               "JOIN incopos.items i ON i.branch_id = l.branch_id AND i.id = l.item_id "
               "LEFT JOIN products p ON p.id = i.product_id "
               "LEFT JOIN incopos.item_groups g ON g.branch_id = i.branch_id AND g.id = i.group_id "
               f"WHERE {sales} GROUP BY 1, 2, 3, 4"),
           "wolt": {(b, d): (n, float(g), good, bad) for b, d, n, g, good, bad in rows(
               "SELECT v.branch_id, o.received_at::date, count(*), sum(o.total_gross), "
               "count(*) FILTER (WHERE o.rating >= 4), count(*) FILTER (WHERE o.rating <= 3) "
               "FROM wolt.orders o JOIN wolt.venues v ON v.id = o.venue_id WHERE o.status = 'DELIVERED' "
               "AND o.received_at >= %(start)s AND o.received_at < %(end)s GROUP BY 1, 2")},
           "shifts": rows(
               f"SELECT s.branch_id, s.paid_at::date, extract(hour FROM s.paid_at) NOT BETWEEN {DAY_FROM} AND {NIGHT_FROM - 1}, "
               "sum(l.quantity * l.price) FROM incopos.sale_lines l "
               f"JOIN incopos.sales s ON s.branch_id = l.branch_id AND s.id = l.sale_id WHERE {sales} GROUP BY 1, 2, 3"),
           "bad_ratings": rows(
               "SELECT v.branch_id, to_char(o.received_at, 'DD.MM HH24:MI'), o.rating, coalesce(o.review_comment, ''), "
               "coalesce(o.raw->'review_attributions', '[]'::jsonb) "
               "FROM wolt.orders o JOIN wolt.venues v ON v.id = o.venue_id WHERE o.status = 'DELIVERED' "
               "AND o.received_at >= %(current)s AND o.received_at < %(end)s AND o.rating <= 3 ORDER BY o.received_at")}
    return raw


def per_period(days_raw: dict, periods: list) -> dict:
    """The daily rows added up into periods (keyed by the period's first day), in the form compute() reads.
    Each earlier period is scaled to the current period's number of days (only changes months)."""
    length = {s: (e - s).days for s, e in periods}
    current = periods[-1][0]

    def key(d):
        return next((s for s, e in periods if s <= d < e), None)

    def scale(s):
        return length[current] / length[s]

    raw = {"branches": days_raw["branches"], "hours": {}, "bad_ratings": days_raw["bad_ratings"],
           "receipts": defaultdict(float), "revenue": defaultdict(float), "units": defaultdict(float),
           "product_revenue": defaultdict(float), "groups": defaultdict(lambda: defaultdict(float)), "wolt": {}}
    # the first day -> the first day of its period, so the opening period is not a normal one
    for name in ("first_store", "first_wolt"):
        raw[name] = {b: key(d) or d for b, d in days_raw[name].items()}
    for name in ("receipts", "revenue"):
        for (b, d), v in days_raw[name].items():
            if (s := key(d)) is not None:
                raw[name][(b, s)] += v * scale(s)
    for b, d, product, group, n, paid in days_raw["lines"]:
        if (s := key(d)) is not None:
            raw["units"][(b, s, product)] += float(n) * scale(s)
            raw["product_revenue"][(b, s, product)] += float(paid) * scale(s)
            raw["groups"][product][group] += float(n)
    wolt = defaultdict(lambda: [0.0, 0.0, 0, 0])
    for (b, d), (n, gross, good, bad) in days_raw["wolt"].items():
        if (s := key(d)) is not None:
            w = wolt[(b, s)]
            w[0] += n * scale(s)
            w[1] += gross * scale(s)
            w[2] += good
            w[3] += bad
    raw["wolt"] = {k: tuple(v) for k, v in wolt.items()}
    raw["receipts"], raw["revenue"] = dict(raw["receipts"]), dict(raw["revenue"])
    raw["units"], raw["product_revenue"] = dict(raw["units"]), dict(raw["product_revenue"])
    return raw


def average(stars: int, rated: int) -> float | None:
    return stars / rated if rated else None


def ratings_trend(kind: str, start: datetime.date, conn) -> dict:
    """Wolt's average rating per period, the last TREND periods up to this one, oldest first:
    {"periods": [{"start", "end", "rated", "bad", "average"}], "normal": the average or None}.
    The normal = all the ratings of the 4 periods before together (each rating counts the same)."""
    first_order = conn.execute("SELECT min(received_at)::date FROM wolt.orders WHERE status = 'DELIVERED'").fetchone()[0]
    kept = [(s, e) for s, e in spans(kind, start, TREND) if first_order and s >= first_order]
    counts = defaultdict(lambda: [0, 0, 0])  # ratings, their stars added up, bad ones
    if kept:
        for day, rated, stars, bad in conn.execute(
                "SELECT received_at::date, count(rating), coalesce(sum(rating), 0), count(*) FILTER (WHERE rating <= 3) "
                "FROM wolt.orders WHERE status = 'DELIVERED' AND received_at >= %(start)s AND received_at < %(end)s "
                "GROUP BY 1", {"start": kept[0][0], "end": kept[-1][1]}).fetchall():
            span = next(s for s, e in kept if s <= day < e)
            for i, v in enumerate((rated, stars, bad)):
                counts[span][i] += v
    rows = [{"start": str(s), "end": str(e - datetime.timedelta(days=1)), "rated": counts[s][0],
             "bad": counts[s][2], "average": average(counts[s][1], counts[s][0])} for s, e in kept]
    before = [counts[s] for s, _ in kept[:-1][-PERIODS:]]
    if not rows or rows[-1]["start"] != str(start):
        return {"periods": rows, "normal": None}
    return {"periods": rows, "normal": average(sum(b[1] for b in before), sum(b[0] for b in before))}


def shifts(rows: list, periods: list, out: dict) -> dict:
    """Each branch's store revenue in the day and the night shift, next to its normal: the same normal
    periods as the branch's revenue (out from compute()), earlier periods scaled to this one's length.
    rows = (branch id, day, night?, revenue). Shaped like out["store"]: {"branches": {name: {"day", "night"}},
    "total", "total_without_new"}, each shift {"today", "normal", "change"}."""
    length = {s: (e - s).days for s, e in periods}
    current = periods[-1][0]
    sums = defaultdict(float)
    for b, d, night, revenue in rows:
        if (s := next((s for s, e in periods if s <= d < e), None)) is not None:
            sums[(b, s, bool(night))] += float(revenue) * length[current] / length[s]
    part = {"branches": {}}
    for name in out["store"]["branches"]:
        info = out["branches"][name]
        normal = [datetime.date.fromisoformat(d) for d in info["store_normal_days"]]
        part["branches"][name] = {shift: compare(sums[(info["id"], current, night)],
                                                 [sums[(info["id"], s, night)] for s in normal])
                                  for shift, night in (("day", False), ("night", True))}
    new = out["new_branches"]
    for suffix, names in (("total", list(part["branches"])), ("total_without_new", [n for n in part["branches"] if n not in new])):
        # like the revenue: in the all-branches total a new branch without a normal counts as 0 before
        part[suffix] = {shift: total([{**part["branches"][n][shift], "normal": 0.0}
                                      if suffix == "total" and n in new and part["branches"][n][shift]["normal"] is None
                                      else part["branches"][n][shift] for n in names])
                        for shift in ("day", "night")} if suffix == "total" or new else None
    return part


def per_span(daily: dict, kept: list, first: dict, names: dict) -> dict:
    """{(branch id, day): revenue} -> {branch name: [revenue per period, None before the branch's first whole
    period]}, each period scaled to the last one's length (only changes months)."""
    length = kept[-1][1] - kept[-1][0]
    out = {}
    for b, name in names.items():
        if first.get(b) is None or first[b] >= kept[-1][1]:
            continue  # no data yet
        out[name] = [None if s < first[b] else
                     sum(v for (bb, d), v in daily.items() if bb == b and s <= d < e) * (length / (e - s))
                     for s, e in kept]
    return out


def whole(rows: list, kept: list, since: datetime.date | None, leave_out: set = frozenset()) -> list:
    """Every branch's revenue together per period (rows = {(branch id, day): ₾} dicts, store and Wolt), the
    branches in leave_out left out, scaled to the last period's length. None for a period that starts before
    since (the first day with Wolt data: before it the total would be the store alone)."""
    length = kept[-1][1] - kept[-1][0]
    return [None if since and s < since else
            sum(v for part in rows for (b, d), v in part.items() if b not in leave_out and s <= d < e) * (length / (e - s))
            for s, e in kept]


def trends(kind: str, start: datetime.date, conn, raw: dict, new: list) -> dict:
    """The revenue in the last TREND periods, oldest first: {"periods": [first days], "store": {branch: [...]},
    "wolt": {branch: [...]}, "total": {"all": [...], "without_new": [...] or None}} (total = store + Wolt, like
    the report's total). raw = fetch()'s rows (the branches' names and first days); new = the new branches."""
    kept = spans(kind, start, TREND)
    params = {"start": kept[0][0], "end": kept[-1][1]}
    store = {(b, d): float(v) for b, d, v in conn.execute(
        "SELECT s.branch_id, s.paid_at::date, sum(l.quantity * l.price) FROM incopos.sale_lines l "
        "JOIN incopos.sales s ON s.branch_id = l.branch_id AND s.id = l.sale_id "
        "WHERE s.paid_at >= %(start)s AND s.paid_at < %(end)s GROUP BY 1, 2", params).fetchall()}
    wolt = {(b, d): float(v) for b, d, v in conn.execute(
        "SELECT v.branch_id, o.received_at::date, sum(o.total_gross) FROM wolt.orders o "
        "JOIN wolt.venues v ON v.id = o.venue_id WHERE o.status = 'DELIVERED' "
        "AND o.received_at >= %(start)s AND o.received_at < %(end)s GROUP BY 1, 2", params).fetchall()}
    since = min(raw["first_wolt"].values(), default=None)
    new_ids = {b for b, name in raw["branches"].items() if name in new}
    return {"periods": [str(s) for s, _ in kept],
            "store": per_span(store, kept, raw["first_store"], raw["branches"]),
            "wolt": per_span(wolt, kept, raw["first_wolt"], raw["branches"]),
            "total": {"all": whole([store, wolt], kept, since),
                      "without_new": whole([store, wolt], kept, since, new_ids) if new_ids else None}}


def numbers(kind: str, start: datetime.date, conn) -> dict:
    """The period's numbers and flags, like a day file of the daily report, plus "period"."""
    periods = bounds(kind, start)
    days_raw = fetch(conn, periods[0][0], periods[-1][1], start)
    out = compute(per_period(days_raw, periods), start, normal=[s for s, _ in periods[:-1]])
    for b, info in out["branches"].items():  # the real first days for the PDF (compute got the period's)
        bid = info["id"]
        for name in ("first_store", "first_wolt"):
            if days_raw[name].get(bid):
                info[name] = str(days_raw[name][bid])
    last = periods[-1][1] - datetime.timedelta(days=1)
    out["period"] = {"kind": kind, "start": str(start), "end": str(last), "days": (periods[-1][1] - start).days,
                     "normal_periods": [[str(s), str(e - datetime.timedelta(days=1))] for s, e in periods[:-1]]}
    out["flags"] = find(out, rules=rules(kind, out["period"]["days"]))
    out["wolt"]["ratings"] = ratings_trend(kind, start, conn)
    out["store"]["shifts"] = shifts(days_raw["shifts"], periods, out)
    out["trend"] = trends(kind, start, conn, days_raw, out["new_branches"])
    return out


def main():
    parser = argparse.ArgumentParser(description="A week's or a month's report numbers.")
    parser.add_argument("--period", choices=["week", "month"], required=True)
    parser.add_argument("--start", type=datetime.date.fromisoformat, help="the first day; default: the last complete one")
    args = parser.parse_args()
    start = args.start or last_complete(args.period, datetime.date.today())
    with connect() as conn:
        print(json.dumps(numbers(args.period, start, conn), ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
