"""Which of the day's changes go into Nino's message: the flags. Reads the numbers that day_numbers.py
works out and picks what is big enough to tell. Only code decides here; no AI.

Rules (set with the owner on real data, 8 Sep – 1 Dec 2026: median 1 line a day, never more than 5):
- Closed: hours with no receipts at all, at a time the branch normally has 10 or more (1 sale an hour
  = only a slow day, not closed). A whole day with no receipts / no Wolt orders: closed, or the data
  didn't come. A closed branch's sales change and Wolt drop go into the same line (one event, one
  line: on 1 Dec 2026 სანაპირო had 0 Wolt orders in its closed hours), and it gets no "sold 0" flags.
- Total: all branches together, store + Wolt revenue added up (without the new branches, like with like),
  up or down 10% or more (4 Dec 2026: a day when every branch fell, but none by 20%, got no line at all).
  One branch swings a lot on an ordinary day, but the branches mostly don't swing together, so the total
  is steadier: 10% there is about as rare as 20% for one branch. Not on a day with missing data (a day
  without Wolt orders loaded would look like a big drop).
- Store: a branch's sales up or down 20% or more against normal.
- Wolt: a branch's orders up or down 25% or more, and by at least 5 orders.
- New branches (day_numbers.py: under 2 months old): only drops; growing is what they do.
- Products: only Tema's own (the food and coffee groups, plus the fresh juices and lemonade made in
  the branches); bought-in drinks, sauces, add-ons and cups never. A product counts if, in the branches
  that are not new, it moved 25% or more and by 20 units or more against what the day as a whole
  would give (normal × the same branches' sales change): so a closed afternoon doesn't flag everything.
- Sold 0: one of Tema's products sold nothing at a branch where 8 or more a day is normal.
- Only news: a product or "sold 0" flag already shown in the 7 days before is skipped.
- Order: closed / missing data first, then the biggest change in ₾. The message takes 5.

Usage:
  uv run python src/tema_ops/daily_report/flags.py --day 2026-11-30
    (writes reports/daily/2026-11-30.json with the numbers and the flags, prints the message lines;
     the 7 days before get a file first if they have none, for "only news")
"""
import argparse
import datetime
import json
import os
from pathlib import Path

import psycopg
from dotenv import find_dotenv, load_dotenv

from tema_ops.daily_report.day_numbers import combined, compute, fetch

CLOSED_MIN_RECEIPTS = 10
TOTAL = 10
STORE = 20
WOLT, WOLT_MIN_ORDERS = 25, 5
PRODUCT, PRODUCT_MIN_UNITS = 25, 20
SOLD_ZERO_MIN = 8
RECENT_DAYS = 7
MAX_LINES = 5
OWN_GROUPS = {"მზა პროდუქცია", "სენდვიჩები", "ყავა"}
OWN_NAMES = {"ფრეში", "ლაიმონ ფრეში", "ლიმონათი"}  # drinks made in the branches; ცივი ჩაი is bought in
FIRST = 1e12  # the weight of closed / missing: always before any change in ₾
BRANCHES_OF = {"სანაპირო": "სანაპიროს", "ლისი": "ლისის", "დოლაბაური": "დოლაბაურის", "ივერთუბანი": "ივერთუბნის"}


def is_own(product: dict) -> bool:
    return product["group"] in OWN_GROUPS or product["name"] in OWN_NAMES


def without(new: list) -> str:
    """"ივერთუბნის გარეშე" (one new branch) or "ახალი ფილიალების გარეშე"."""
    return f"{BRANCHES_OF.get(new[0], new[0])} გარეშე" if len(new) == 1 else "ახალი ფილიალების გარეშე"


DAILY = {"total": TOTAL, "store": STORE, "wolt": WOLT, "wolt_min_orders": WOLT_MIN_ORDERS, "product": PRODUCT,
         "product_min_units": PRODUCT_MIN_UNITS, "sold_zero_min": SOLD_ZERO_MIN}


def find(numbers: dict, recent: set = frozenset(), rules: dict = DAILY) -> list:
    """Every flag of the day, most important first. recent = keys of flags shown in the 7 days before.
    rules = the cut-offs (DAILY here; periods.py has the weekly and monthly ones)."""
    STORE, WOLT, WOLT_MIN_ORDERS = rules["store"], rules["wolt"], rules["wolt_min_orders"]
    PRODUCT, PRODUCT_MIN_UNITS, SOLD_ZERO_MIN = rules["product"], rules["product_min_units"], rules["sold_zero_min"]
    flags, new = [], set(numbers["new_branches"])
    store = numbers["store"]["branches"]
    missing = {m["branch"] for m in numbers["missing"] if m["source"] == "store"}
    for m in numbers["missing"]:
        flags.append({"kind": "missing", "branch": m["branch"], "source": m["source"], "weight": FIRST, "key": None})

    whole = combined(numbers)
    t = (whole["total_without_new"] or whole["total"])["revenue"]
    if not numbers["missing"] and t["change"] is not None and abs(t["change"]) >= rules["total"]:
        flags.append({"kind": "total", "change": t["change"], "today": t["today"], "normal": t["normal"],
                      "without": numbers["new_branches"], "weight": abs(t["today"] - t["normal"]), "key": None})

    def big(stat, cutoff, branch):
        c = stat["change"]
        return c is not None and abs(c) >= cutoff and not (branch in new and c > 0)

    def wolt_big(b):
        w = numbers["wolt"]["branches"].get(b)
        return w is not None and big(w["orders"], WOLT, b) and abs(w["orders"]["today"] - w["orders"]["normal"]) >= WOLT_MIN_ORDERS

    closed = {}
    for g in numbers["gaps"]:
        if g["normal_receipts"] >= CLOSED_MIN_RECEIPTS:
            closed.setdefault(g["branch"], []).append([g["from"], g["to"]])
    for b, hours in closed.items():
        flags.append({"kind": "closed", "branch": b, "hours": hours, "weight": FIRST, "key": None,
                      "change": store[b]["revenue"]["change"] if big(store[b]["revenue"], STORE, b) else None,
                      "wolt_change": numbers["wolt"]["branches"][b]["orders"]["change"] if wolt_big(b) else None})
    for b, s in store.items():
        if b not in closed and b not in missing and big(s["revenue"], STORE, b):
            r = s["revenue"]
            flags.append({"kind": "store", "branch": b, "change": r["change"], "today": r["today"],
                          "normal": r["normal"], "weight": abs(r["today"] - r["normal"]), "key": None})
    for b, w in numbers["wolt"]["branches"].items():
        if b not in closed and wolt_big(b):  # a closed branch's Wolt drop is in its closed line
            o, r = w["orders"], w["revenue"]
            flags.append({"kind": "wolt", "branch": b, "change": o["change"], "today": o["today"], "normal": o["normal"],
                          "weight": abs(r["today"] - (r["normal"] or 0)), "key": None})

    base = numbers["store"]["total_without_new"] or numbers["store"]["total"]
    day_change = (base["revenue"]["change"] or 0) / 100
    branch_change = {b: (s["revenue"]["change"] or 0) / 100 for b, s in store.items()}
    for p in filter(is_own, numbers["products"]):
        price = p.get("price") or 0  # older JSON files have no price
        t = p["total_without_new"] if new else p["total"]
        if t and t["normal"]:
            expected = t["normal"] * (1 + day_change)
            off = t["today"] - expected
            key = ["product", p["name"], off > 0]
            if abs(off) >= PRODUCT_MIN_UNITS and expected and abs(off) / expected * 100 >= PRODUCT and tuple(key) not in recent:
                old = {b: s for b, s in p["branches"].items() if b not in new and s["normal"]}
                same = [b for b, s in old.items() if (s["today"] - s["normal"] * (1 + branch_change[b]) > 0) == (off > 0)]
                flags.append({"kind": "product", "product": p["name"], "change": t["change"], "today": t["today"],
                              "normal": t["normal"], "where": "all" if len(same) == len(old) else same,
                              "weight": abs(off) * price, "key": key})
        for b, s in p["branches"].items():
            key = ["zero", p["name"], b]
            if (b not in new and b not in missing and b not in closed and s["today"] == 0
                    and (s["normal"] or 0) >= SOLD_ZERO_MIN and tuple(key) not in recent):
                flags.append({"kind": "zero", "product": p["name"], "branch": b, "normal": s["normal"],
                              "weight": s["normal"] * price, "key": key})
    return sorted(flags, key=lambda f: -f["weight"])


def at(branch: str) -> str:
    """სანაპირო -> სანაპიროში, ლისი -> ლისში"""
    return (branch[:-1] if branch.endswith("ი") else branch) + "ში"


def percent(change: float) -> str:
    return ("+" if change > 0 else "−") + f"{abs(round(change))}%"


def more_or_less(change: float) -> str:
    return "მეტი" if change > 0 else "ნაკლები"


def describe(flag: dict) -> str:
    """The flag as a plain Georgian line: the message's fallback when the AI can't write it."""
    kind = flag["kind"]
    if kind == "total":
        whose = f", {without(flag['without'])}" if flag["without"] else ""
        return f"სულ (ფილიალები + Wolt){whose} — შემოსავალი {more_or_less(flag['change'])} ({percent(flag['change'])})"
    if kind == "missing":
        what = "არცერთი ჩეკი" if flag["source"] == "store" else "არცერთი Wolt შეკვეთა"
        return f"{flag['branch']} — მთელი დღე {what}: დაკეტილი იყო ან მონაცემები არ მოვიდა"
    if kind == "closed":
        hours = ", ".join(f"{a:02d}:00–{b:02d}:00" for a, b in flag["hours"])
        also = []
        if flag["change"] is not None:
            also.append(f"გაყიდვები {more_or_less(flag['change'])} ({percent(flag['change'])})")
        if flag.get("wolt_change") is not None:
            also.append(f"Wolt შეკვეთები {more_or_less(flag['wolt_change'])} ({percent(flag['wolt_change'])})")
        return f"{flag['branch']} — {hours} არ მუშაობდა" + (f"; {', '.join(also)}" if also else "")
    if kind == "store":
        return f"{flag['branch']} — გაყიდვები {more_or_less(flag['change'])} ({percent(flag['change'])})"
    if kind == "wolt":
        return f"Wolt, {flag['branch']} — შეკვეთები {more_or_less(flag['change'])} ({percent(flag['change'])})"
    if kind == "product":
        where = "ყველა ფილიალში" if flag["where"] == "all" else " და ".join(at(b) for b in flag["where"])
        return f"{flag['product']} — {where} {more_or_less(flag['change'])} ({percent(flag['change'])})"
    return f"{flag['product']} — {at(flag['branch'])} არცერთი (ჩვეულებრივ {round(flag['normal'])})"


def recent_keys(folder: Path, day: datetime.date) -> set:
    """Keys of the flags the message showed in the 7 days before (from those days' saved JSON).
    A day without a file counts as nothing shown."""
    keys = set()
    for back in range(1, RECENT_DAYS + 1):
        path = folder / f"{day - datetime.timedelta(days=back)}.json"
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            keys |= {tuple(f["key"]) for f in saved.get("flags", [])[:MAX_LINES] if f.get("key")}
    return keys


def save(folder: Path, numbers: dict):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{numbers['day']}.json").write_text(json.dumps(numbers, ensure_ascii=False, indent=1), encoding="utf-8")


def flagged_day(day: datetime.date, folder: Path, conn, history: bool = True) -> dict:
    """The day's numbers (always worked out fresh) with its flags, saved as <folder>/<day>.json.
    "Only news" needs to know what the 7 days before showed: a day of those without a file is worked out
    first, oldest first. (Every morning's run leaves its file, so this only matters for a day picked by hand.)"""
    if history:
        for back in range(RECENT_DAYS, 0, -1):
            before = day - datetime.timedelta(days=back)
            if not (folder / f"{before}.json").exists():
                flagged_day(before, folder, conn, history=False)
    numbers = compute(fetch(conn, day), day)
    numbers["flags"] = find(numbers, recent_keys(folder, day))
    save(folder, numbers)
    return numbers


def connect():
    load_dotenv(find_dotenv(usecwd=True))
    return psycopg.connect(os.environ["AI_DATABASE_URL"])  # the read-only user


def main():
    parser = argparse.ArgumentParser(description="The daily report's flags for one day.")
    parser.add_argument("--day", type=datetime.date.fromisoformat,
                        default=datetime.date.today() - datetime.timedelta(days=1), help="default: yesterday")
    parser.add_argument("--reports", type=Path, default=Path("reports/daily"), help="where the day JSON files are")
    args = parser.parse_args()
    with connect() as conn:
        numbers = flagged_day(args.day, args.reports, conn)
    shown = numbers["flags"][:MAX_LINES]
    print(f"{args.day}: {len(numbers['flags'])} flags, the message shows {len(shown)}")
    for i, flag in enumerate(shown, 1):
        print(f"{i}. {describe(flag)}")


if __name__ == "__main__":
    main()
