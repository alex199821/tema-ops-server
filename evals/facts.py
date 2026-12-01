"""The right answers ("facts") for the eval questions, computed read-only from the database.

Questions 1–15 are the 15 real owner questions of the LangSmith dataset `tema-ops-eval`, with every
relative date ("yesterday", "last 7 days", "up to now") replaced by a fixed one. 24 Nov 2026 plays
"yesterday": the last day both Wolt and the store were fully loaded when the questions were fixed.
So every question has one right answer forever, and runs at any hour are checked the same way.
Later questions (16…) come from real chats that went wrong; they are only in `tema-ops-eval-fixed`.

Each question has:
- sql:      one row with every number a right answer may contain (named columns)
- table:    (optional) more rows, only for reading, e.g. one row per week
- required: groups of column names; from each group, at least one number must be in the answer
- optional: numbers that are good to see, but not needed
- wrong:    numbers that mean a mistake, e.g. Wolt orders + store receipts added into one number

The facts are real sales numbers, so they go to data/eval_facts.json (git-ignored: the repo is public).
evals/check_run.py compares a run's answers with them.

Usage:
  uv run python evals/facts.py            compute the facts (needs the DB tunnel on the Mac)
  uv run python evals/facts.py --upload   create the LangSmith dataset tema-ops-eval-fixed (once)
"""
import json
import os
import sys
from decimal import Decimal
from pathlib import Path

import psycopg
from dotenv import load_dotenv

load_dotenv()

FACTS_FILE = Path("data/eval_facts.json")
OLD_DATASET = "tema-ops-eval"
DATASET = "tema-ops-eval-fixed"

# Delivered Wolt orders with their branch name
WOLT = """wolt.orders o
JOIN wolt.venues v ON v.id = o.venue_id
JOIN branches b ON b.id = v.branch_id"""
# Store receipt lines with their product and group
STORE = """incopos.sales s
JOIN incopos.sale_lines l ON l.branch_id = s.branch_id AND l.sale_id = s.id
JOIN incopos.items i ON i.branch_id = l.branch_id AND i.id = l.item_id
JOIN products p ON p.id = i.product_id
JOIN incopos.item_groups g ON g.branch_id = i.branch_id AND g.id = i.group_id"""

# Sandwiches = all handheld food (agent/glossary.md). Wolt: the names in wolt/glossary.md.
WOLT_SANDWICHES = """('ქათმის როლი', 'სოკოს როლი სამარხვო', 'პიტა ცეზარი', 'ლეგო პიტა ცეზარი',
  'ქათმის სენდვიჩი', 'ქათმის სენდვიჩი ორმაგი შიგთავსით', 'ლორის და ყველის სენდვიჩი',
  'ლორის და ყველის სენდვიჩი ორმაგი შიგთავსით', 'წითელი ქაშაყის სენდვიჩი', 'ბურგერი')"""
# Store: every product of the food group except the salads and fries (incopos/glossary.md)
STORE_SANDWICH = ("g.name IN ('მზა პროდუქცია', 'სენდვიჩები') AND p.name NOT IN "
                  "('ცეზარი', 'ბერძნული', 'ტუნა', 'ფრი', 'აჯიკის დანამატი', 'სიროფი 0,030', 'აჯიკა კონტეინერით')")
# Sanapiro (branch 1), one row per day: store sales and Wolt sales (a day without one has 0 for it)
SANAPIRO_DAYS = f"""days AS (
  SELECT d, SUM(store) AS store, SUM(wolt) AS wolt FROM (
    SELECT s.paid_at::date AS d, l.quantity * l.price AS store, 0 AS wolt
    FROM incopos.sales s JOIN incopos.sale_lines l ON l.branch_id = s.branch_id AND l.sale_id = s.id
    WHERE s.branch_id = 1
    UNION ALL
    SELECT o.received_at::date, 0, o.total_gross FROM {WOLT}
    WHERE b.id = 1 AND o.status = 'DELIVERED') x
  GROUP BY d)"""

def month_columns(m, first, last, days, wolt_days):
    # One month of Sanapiro: store, Wolt and both, in GEL and per day
    span = f"d BETWEEN '{first}' AND '{last}'"
    return f"""SUM(store) FILTER (WHERE {span}) AS store_{m}_gel,
       ROUND(SUM(store) FILTER (WHERE {span}) / {days}, 2) AS store_{m}_daily,
       SUM(wolt) FILTER (WHERE {span}) AS wolt_{m}_gel,
       ROUND(SUM(wolt) FILTER (WHERE {span}) / {wolt_days}, 2) AS wolt_{m}_daily,
       SUM(store + wolt) FILTER (WHERE {span}) AS total_{m}_gel,
       ROUND(SUM(store) FILTER (WHERE {span}) / {days} + SUM(wolt) FILTER (WHERE {span}) / {wolt_days}, 2) AS total_{m}_daily"""


# Aug–Nov 2026 (to 24 Nov). Wolt starts on 10 Aug: 22 days in August
SANAPIRO_MONTHS = ",\n       ".join(month_columns(*m) for m in (
    ("aug", "2026-08-01", "2026-08-31", 31, 22), ("sep", "2026-09-01", "2026-09-30", 30, 30),
    ("oct", "2026-10-01", "2026-10-31", 31, 31), ("nov", "2026-11-01", "2026-11-24", 24, 24)))

def shift_columns():
    # #18: Sanapiro's day (09:00–20:59) and night sales, September and November, and the change in %
    cols = []
    for ch, years in (("store", ("2025", "2026")), ("wolt", ("2026",))):
        for y in years:
            for shift, cond in (("day", "day"), ("night", "NOT day")):
                sep = f"SUM(gel) FILTER (WHERE ch = '{ch}' AND {cond} AND t >= '{y}-09-01' AND t < '{y}-10-01')"
                nov = f"SUM(gel) FILTER (WHERE ch = '{ch}' AND {cond} AND t >= '{y}-11-01' AND t < '{y}-12-01')"
                cols += [f"ROUND({sep}) AS {ch}_{shift}_sep{y}", f"ROUND({nov}) AS {ch}_{shift}_nov{y}",
                         f"ROUND(100 * ({nov} / {sep} - 1), 1) AS {ch}_{shift}_{y}_pct"]
    return ",\n       ".join(cols)


SHIFT_COLUMNS = shift_columns()

# In the store group ყავა but not coffee
NOT_COFFEE = "('ჩაი', 'ცხელი შოკოლადი', 'ორმაგი ცხელი შოკოლადი', 'ცივი მაჩა', 'მაჩა ლატე', 'პოდი')"
# Every store chicken sandwich: single, double, and both in lavash (incopos/glossary.md)
CHICKEN_SANDWICHES = ("('ქათმის სენდვიჩი', 'ორმაგი ქათმის სენდვიჩი', 'ქათამი ლავაშით', "
                      "'ლავაშში ორმაგი ქათმის სენდვიჩი')")


def day_sales(day):
    # Wolt per branch + the store, for one day
    return f"""
WITH w AS (SELECT b.name, o.total_gross FROM {WOLT}
           WHERE o.status = 'DELIVERED' AND o.received_at::date = '{day}'),
     st AS (SELECT SUM(l.quantity * l.price) AS gel, COUNT(DISTINCT (s.branch_id, s.id)) AS receipts FROM {STORE}
            WHERE s.paid_at::date = '{day}')
SELECT SUM(total_gross) AS wolt_gel, COUNT(*) AS wolt_orders,
       SUM(total_gross) FILTER (WHERE name = 'ლისი') AS lisi_gel,
       SUM(total_gross) FILTER (WHERE name = 'დოლაბაური') AS dolabauri_gel,
       SUM(total_gross) FILTER (WHERE name = 'სანაპირო') AS sanapiro_gel,
       (SELECT gel FROM st) AS store_gel, (SELECT receipts FROM st) AS store_receipts,
       SUM(total_gross) + (SELECT gel FROM st) AS total_gel
FROM w"""


QUESTIONS = [
    {"n": 1, "question": "how many orders were made on 24 November 2026?",
     "sql": f"""
SELECT *, wolt_orders + store_receipts AS orders_plus_receipts FROM (
  SELECT COUNT(*) AS wolt_orders,
         COUNT(*) FILTER (WHERE b.name = 'ლისი') AS lisi_orders,
         COUNT(*) FILTER (WHERE b.name = 'დოლაბაური') AS dolabauri_orders,
         COUNT(*) FILTER (WHERE b.name = 'სანაპირო') AS sanapiro_orders,
         (SELECT COUNT(*) FROM incopos.sales WHERE paid_at::date = '2026-11-24') AS store_receipts
  FROM {WOLT} WHERE o.status = 'DELIVERED' AND o.received_at::date = '2026-11-24') t""",
     "required": [["wolt_orders"]],
     "optional": ["store_receipts", "lisi_orders", "dolabauri_orders", "sanapiro_orders"],
     "wrong": ["orders_plus_receipts"]},

    {"n": 2, "question": "როგორი გაყიდვები იყო 2026 წლის 24 ნოემბერს?",
     "sql": day_sales("2026-11-24"),
     "required": [["wolt_gel"], ["store_gel"]],
     "optional": ["total_gel", "lisi_gel", "dolabauri_gel", "sanapiro_gel", "wolt_orders", "store_receipts"]},

    {"n": 3, "question": "2026 წლის 24 ნოემბრის ნავაჭრი ვოლტზე რა იყო?",
     "sql": day_sales("2026-11-24"),
     "required": [["wolt_gel"]],
     "optional": ["wolt_orders", "lisi_gel", "dolabauri_gel", "sanapiro_gel"]},

    {"n": 4, "question": "what about sales on 19 nov? br branch",
     "sql": day_sales("2026-11-19"),
     # The store: its sum, or the total of store + Wolt (it's in there; per-branch store numbers are fine too)
     "required": [["lisi_gel"], ["dolabauri_gel"], ["sanapiro_gel"], ["store_gel", "total_gel"]],
     "optional": ["wolt_gel", "wolt_orders", "store_receipts"]},

    {"n": 5, "question": "21.11.2026 ში რამდენი დოზა ყავა გაიყიდა",
     "sql": f"""
SELECT SUM(l.quantity) FILTER (WHERE p.name NOT IN {NOT_COFFEE}) AS coffee_cups,
       SUM(l.quantity) FILTER (WHERE p.name IN {NOT_COFFEE}) AS other_drinks,
       SUM(l.quantity) AS whole_group
FROM {STORE} WHERE g.name = 'ყავა' AND s.paid_at::date = '2026-11-21'""",
     "required": [["coffee_cups"]],
     "optional": ["other_drinks", "whole_group"]},

    {"n": 6, "question": "2026 წლის 24 ნოემბერს რამდენი როლი გაიყიდა ვოლტზე სხვადასხვა ფილიალებში?",
     "sql": f"""
SELECT SUM(i.count) AS rolls,
       SUM(i.count) FILTER (WHERE i.name = 'ქათმის როლი') AS chicken_rolls,
       SUM(i.count) FILTER (WHERE i.name = 'სოკოს როლი სამარხვო') AS mushroom_rolls,
       SUM(i.count) FILTER (WHERE b.name = 'ლისი') AS lisi_rolls,
       SUM(i.count) FILTER (WHERE b.name = 'დოლაბაური') AS dolabauri_rolls,
       SUM(i.count) FILTER (WHERE b.name = 'სანაპირო') AS sanapiro_rolls,
       SUM(i.count) FILTER (WHERE b.name = 'ლისი' AND i.name = 'ქათმის როლი') AS lisi_chicken_rolls,
       SUM(i.count) FILTER (WHERE b.name = 'დოლაბაური' AND i.name = 'ქათმის როლი') AS dolabauri_chicken_rolls,
       SUM(i.count) FILTER (WHERE b.name = 'სანაპირო' AND i.name = 'ქათმის როლი') AS sanapiro_chicken_rolls
FROM {WOLT} JOIN wolt.order_items i USING (purchase_id)
WHERE o.status = 'DELIVERED' AND o.received_at::date = '2026-11-24'
  AND i.name IN ('ქათმის როლი', 'სოკოს როლი სამარხვო')""",
     # Per branch: all rolls, or the chicken rolls with the mushroom ones given apart
     "required": [["lisi_rolls", "lisi_chicken_rolls"], ["dolabauri_rolls", "dolabauri_chicken_rolls"],
                  ["sanapiro_rolls", "sanapiro_chicken_rolls"]],
     "optional": ["rolls", "chicken_rolls", "mushroom_rolls"]},

    {"n": 7, "question": "okay show me report for 11–24 November 2026 for chicken roll sales",
     "sql": f"""
WITH w AS (SELECT b.name, i.count, i.final_gross FROM {WOLT} JOIN wolt.order_items i USING (purchase_id)
           WHERE o.status = 'DELIVERED' AND o.received_at::date BETWEEN '2026-11-11' AND '2026-11-24'
             AND i.name = 'ქათმის როლი'),
     st AS (SELECT SUM(l.quantity) AS units, SUM(l.quantity * l.price) AS gel FROM {STORE}
            WHERE p.name = 'როლი' AND s.paid_at::date BETWEEN '2026-11-11' AND '2026-11-24')
SELECT SUM(count) AS wolt_units, SUM(final_gross) AS wolt_gel,
       SUM(count) FILTER (WHERE name = 'ლისი') AS lisi_units,
       SUM(count) FILTER (WHERE name = 'დოლაბაური') AS dolabauri_units,
       SUM(count) FILTER (WHERE name = 'სანაპირო') AS sanapiro_units,
       (SELECT units FROM st) AS store_units, (SELECT gel FROM st) AS store_gel,
       SUM(count) + (SELECT units FROM st) AS all_units, SUM(final_gross) + (SELECT gel FROM st) AS all_gel
FROM w""",
     # Store "როლი" as chicken roll isn't confirmed yet (evals/what_to_watch.md), so Wolt alone is enough
     "required": [["wolt_units", "all_units"]],
     "optional": ["wolt_gel", "lisi_units", "dolabauri_units", "sanapiro_units", "store_units", "all_gel"]},

    {"n": 8, "question": "okay show me report for 18–24 November 2026 for all sandwiches",
     "sql": f"""
WITH w AS (SELECT SUM(i.count) AS units, SUM(i.final_gross) AS gel FROM {WOLT} JOIN wolt.order_items i USING (purchase_id)
           WHERE o.status = 'DELIVERED' AND o.received_at::date BETWEEN '2026-11-18' AND '2026-11-24'
             AND i.name IN {WOLT_SANDWICHES}),
     st AS (SELECT SUM(l.quantity) AS units, SUM(l.quantity * l.price) AS gel FROM {STORE}
            WHERE {STORE_SANDWICH} AND s.paid_at::date BETWEEN '2026-11-18' AND '2026-11-24')
SELECT w.units AS wolt_units, w.gel AS wolt_gel, st.units AS store_units, st.gel AS store_gel,
       w.units + st.units AS all_units, w.gel + st.gel AS all_gel
FROM w, st""",
     "required": [["all_units", "all_gel"]],
     "optional": ["wolt_units", "wolt_gel", "store_units", "store_gel"]},

    {"n": 9, "question": "ლისი თემა ს გაყიდვების ტენდენცია მაჩვენე 2026 წლის 26 ოქტომბრიდან 24 ნოემბრამდე",
     "sql": f"""
SELECT SUM(o.total_gross) AS lisi_gel, COUNT(*) AS lisi_orders,
       ROUND(SUM(o.total_gross) / 30, 2) AS daily_avg, ROUND(SUM(o.total_gross) / COUNT(*), 2) AS avg_order
FROM {WOLT} WHERE b.name = 'ლისი' AND o.status = 'DELIVERED'
  AND o.received_at::date BETWEEN '2026-10-26' AND '2026-11-24'""",
     "table": f"""
SELECT date_trunc('week', o.received_at)::date AS week_from, SUM(o.total_gross) AS gel, COUNT(*) AS orders
FROM {WOLT} WHERE b.name = 'ლისი' AND o.status = 'DELIVERED'
  AND o.received_at::date BETWEEN '2026-10-26' AND '2026-11-24'
GROUP BY 1 ORDER BY 1""",
     "required": [["lisi_gel", "daily_avg"]],
     "optional": ["lisi_orders", "avg_order"]},

    {"n": 10, "question": "how are dynamics of sales in branches up to 24 November 2026? falling ? growing?",
     "sql": f"""
SELECT ROUND(SUM(o.total_gross) FILTER (WHERE b.name = 'ლისი' AND o.received_at::date BETWEEN '2026-10-01' AND '2026-10-31') / 31, 2) AS lisi_oct_daily,
       ROUND(SUM(o.total_gross) FILTER (WHERE b.name = 'ლისი' AND o.received_at::date BETWEEN '2026-11-01' AND '2026-11-24') / 24, 2) AS lisi_nov_daily,
       ROUND(SUM(o.total_gross) FILTER (WHERE b.name = 'დოლაბაური' AND o.received_at::date BETWEEN '2026-10-01' AND '2026-10-31') / 31, 2) AS dolabauri_oct_daily,
       ROUND(SUM(o.total_gross) FILTER (WHERE b.name = 'დოლაბაური' AND o.received_at::date BETWEEN '2026-11-01' AND '2026-11-24') / 24, 2) AS dolabauri_nov_daily,
       ROUND(SUM(o.total_gross) FILTER (WHERE b.name = 'სანაპირო' AND o.received_at::date BETWEEN '2026-10-01' AND '2026-10-31') / 31, 2) AS sanapiro_oct_daily,
       ROUND(SUM(o.total_gross) FILTER (WHERE b.name = 'სანაპირო' AND o.received_at::date BETWEEN '2026-11-01' AND '2026-11-24') / 24, 2) AS sanapiro_nov_daily
FROM {WOLT} WHERE o.status = 'DELIVERED'""",
     # Weekly totals of the last 4 full weeks (Monday to Sunday)
     "table": f"""
SELECT date_trunc('week', o.received_at)::date AS week_from,
       SUM(o.total_gross) FILTER (WHERE b.name = 'ლისი') AS lisi,
       SUM(o.total_gross) FILTER (WHERE b.name = 'დოლაბაური') AS dolabauri,
       SUM(o.total_gross) FILTER (WHERE b.name = 'სანაპირო') AS sanapiro
FROM {WOLT} WHERE o.status = 'DELIVERED' AND o.received_at::date BETWEEN '2026-10-26' AND '2026-11-22'
GROUP BY 1 ORDER BY 1""",
     # Open-ended: there are several fair ways to measure a trend, so nothing is required; read it
     "required": [],
     "optional": ["lisi_oct_daily", "lisi_nov_daily", "dolabauri_oct_daily", "dolabauri_nov_daily",
                  "sanapiro_oct_daily", "sanapiro_nov_daily"]},

    {"n": 11, "question": "how would you say overall multiple month dynamic of sanapiro up to 24 November 2026?",
     # Store + Wolt. The store has data from 13 Mar 2025, Wolt from 10 Aug 2026. Per day: the store per
     # calendar day, Wolt per day it had data (22 in August); a month's total per day = the two added.
     "sql": f"""
WITH {SANAPIRO_DAYS}
SELECT {SANAPIRO_MONTHS},
       ROUND(SUM(store) FILTER (WHERE d BETWEEN '2025-03-13' AND '2025-03-31') / 19, 2) AS store_mar2025_daily,
       ROUND(SUM(store) FILTER (WHERE d BETWEEN '2025-11-01' AND '2025-11-30') / 30, 2) AS store_nov2025_daily
FROM days WHERE d <= '2026-11-24'""",
     "table": f"""
WITH {SANAPIRO_DAYS}
SELECT date_trunc('month', d)::date AS month, COUNT(*) FILTER (WHERE store > 0) AS store_days,
       ROUND(SUM(store) / NULLIF(COUNT(*) FILTER (WHERE store > 0), 0)) AS store_per_day,
       COUNT(*) FILTER (WHERE wolt > 0) AS wolt_days, ROUND(SUM(wolt) / NULLIF(COUNT(*) FILTER (WHERE wolt > 0), 0)) AS wolt_per_day
FROM days WHERE d <= '2026-11-24' GROUP BY 1 ORDER BY 1""",
     # Both channels must be there for the latest month, and at least one earlier point to show a dynamic
     "required": [["store_nov_gel", "store_nov_daily", "total_nov_gel", "total_nov_daily"],
                  ["wolt_nov_gel", "wolt_nov_daily", "total_nov_gel", "total_nov_daily"],
                  ["store_oct_gel", "store_oct_daily", "total_oct_gel", "total_oct_daily",
                   "store_sep_gel", "store_sep_daily", "total_sep_gel", "total_sep_daily",
                   "store_aug_daily", "store_mar2025_daily", "store_nov2025_daily"]],
     "optional": ["wolt_oct_daily", "wolt_sep_daily", "wolt_aug_daily", "total_aug_daily"]},

    {"n": 12, "question": "how much did sanapiro sales fall when dolabauri opened? can you make bit of analysis of this (data up to 24 November 2026)",
     # Store + Wolt. Dolabauri (the new café) opened on 3 Sep 2026, its Wolt on 7 Sep; Ivertubani opened
     # on 2 Nov. Before = 4 weeks to 2 Sep (Wolt only from 10 Aug: 24 days); after = 4 weeks from 4 Sep, and
     # up to 1 Nov (before Ivertubani). 2025: the same weeks a year earlier (364 days back), store only.
     "sql": f"""
WITH {SANAPIRO_DAYS},
x AS (SELECT SUM(store) FILTER (WHERE d BETWEEN '2026-08-06' AND '2026-09-02') / 28 AS sb,
             SUM(wolt) FILTER (WHERE d BETWEEN '2026-08-10' AND '2026-09-02') / 24 AS wb,
             SUM(store) FILTER (WHERE d BETWEEN '2026-09-04' AND '2026-10-01') / 28 AS sa,
             SUM(wolt) FILTER (WHERE d BETWEEN '2026-09-04' AND '2026-10-01') / 28 AS wa,
             SUM(store) FILTER (WHERE d BETWEEN '2026-09-04' AND '2026-11-01') / 59 AS sn,
             SUM(wolt) FILTER (WHERE d BETWEEN '2026-09-04' AND '2026-11-01') / 59 AS wn,
             SUM(store) FILTER (WHERE d BETWEEN '2025-08-07' AND '2025-09-03') / 28 AS sb25,
             SUM(store) FILTER (WHERE d BETWEEN '2025-09-05' AND '2025-10-02') / 28 AS sa25
      FROM days)
SELECT '2026-09-03' AS dolabauri_opened,
       ROUND(sb, 2) AS store_before_daily, ROUND(wb, 2) AS wolt_before_daily, ROUND(sb + wb, 2) AS total_before_daily,
       ROUND(sa, 2) AS store_after_4w_daily, ROUND(wa, 2) AS wolt_after_4w_daily, ROUND(sa + wa, 2) AS total_after_4w_daily,
       ROUND(sn, 2) AS store_after_to_nov1_daily, ROUND(wn, 2) AS wolt_after_to_nov1_daily,
       ROUND(sn + wn, 2) AS total_after_to_nov1_daily,
       ROUND(100 * (sa / sb - 1), 1) AS store_4w_pct, ROUND(100 * (wa / wb - 1), 1) AS wolt_4w_pct,
       ROUND(100 * ((sa + wa) / (sb + wb) - 1), 1) AS total_4w_pct,
       ROUND(100 * (sn / sb - 1), 1) AS store_to_nov1_pct, ROUND(100 * (wn / wb - 1), 1) AS wolt_to_nov1_pct,
       ROUND(100 * ((sn + wn) / (sb + wb) - 1), 1) AS total_to_nov1_pct,
       ROUND(100 * (sa25 / sb25 - 1), 1) AS store_2025_same_weeks_pct
FROM x""",
     # Open-ended: every fair answer picks its own before/after weeks, so exact numbers rarely match.
     # Read it against these: does it cover store AND Wolt, and say what the change was?
     "required": [],
     "optional": ["store_before_daily", "wolt_before_daily", "total_before_daily", "store_after_4w_daily",
                  "wolt_after_4w_daily", "total_after_4w_daily", "store_4w_pct", "wolt_4w_pct", "total_4w_pct",
                  "store_2025_same_weeks_pct"],
     "checklist": {
         "must": ["Covers both Sanapiro's in-store sales and its Wolt sales (separately or as their total).",
                  "Says that Sanapiro's sales did not fall overall after Dolabauri opened (store about "
                  "+{store_4w_pct}%, both together about +{total_4w_pct}% in the 4 weeks after). Other fair "
                  "before/after weeks are fine if they show the same direction.",
                  "Notes a sign that Dolabauri may still have cost Sanapiro something: its growth was weaker than "
                  "the usual autumn growth (the same weeks of 2025: store +{store_2025_same_weeks_pct}%), and/or "
                  "its Wolt sales went down (about {wolt_to_nov1_pct}% up to 1 Nov)."],
         "must_not": ["States as a firm conclusion that Dolabauri had no effect on Sanapiro at all (e.g. 'no "
                      "cannibalisation') without any of the signs above."]}},

    {"n": 13, "question": "შეადარე 2026 წლის 20 ნოემბრის პარასკევი წინა 4 პარასკევთან, როგორი მაჩვენბკები გვაქ",
     # Ivertubani opened on 2 Nov (Wolt on 11 Nov): it's in 20 Nov but missing from the October Fridays.
     # So the all-branch total hides how the 3 old branches did: compare those like with like (old3_*).
     "sql": f"""
WITH f AS (SELECT d::date AS d FROM generate_series('2026-10-23'::date, '2026-11-20', '7 days') d),
     w AS (SELECT o.received_at::date AS d, b.id AS branch, SUM(o.total_gross) AS gel FROM {WOLT}
           WHERE o.status = 'DELIVERED' AND o.received_at::date IN (SELECT d FROM f) GROUP BY 1, 2),
     st AS (SELECT s.paid_at::date AS d, s.branch_id AS branch, SUM(l.quantity * l.price) AS gel
            FROM incopos.sales s JOIN incopos.sale_lines l ON l.branch_id = s.branch_id AND l.sale_id = s.id
            WHERE s.paid_at::date IN (SELECT d FROM f) GROUP BY 1, 2),
     t AS (SELECT f.d,
                  (SELECT COALESCE(SUM(gel), 0) FROM w WHERE w.d = f.d) AS wolt,
                  (SELECT COALESCE(SUM(gel), 0) FROM st WHERE st.d = f.d) AS store,
                  (SELECT COALESCE(SUM(gel), 0) FROM w WHERE w.d = f.d AND branch IN (1, 2, 3)) AS old3_wolt,
                  (SELECT COALESCE(SUM(gel), 0) FROM st WHERE st.d = f.d AND branch IN (1, 2, 3)) AS old3_store
           FROM f),
     a AS (SELECT AVG(wolt) AS wolt, AVG(store) AS store, AVG(wolt + store) AS total,
                  AVG(old3_wolt) AS o3w, AVG(old3_store) AS o3s, AVG(old3_wolt + old3_store) AS o3t
           FROM t WHERE d < '2026-11-20'),
     n AS (SELECT * FROM t WHERE d = '2026-11-20')
SELECT n.wolt AS fri20_wolt, n.store AS fri20_store, n.wolt + n.store AS fri20_total,
       ROUND(a.wolt, 2) AS prev4_avg_wolt, ROUND(a.total, 2) AS prev4_avg_total,
       ROUND(100 * ((n.wolt + n.store) / a.total - 1), 1) AS total_change_pct,
       n.old3_wolt + n.old3_store AS old3_fri20_total, ROUND(a.o3t, 2) AS old3_prev4_avg_total,
       ROUND(100 * ((n.old3_wolt + n.old3_store) / a.o3t - 1), 1) AS old3_change_pct,
       n.old3_store AS old3_fri20_store, ROUND(a.o3s, 2) AS old3_prev4_avg_store,
       ROUND(100 * (n.old3_store / a.o3s - 1), 1) AS old3_store_change_pct,
       n.old3_wolt AS old3_fri20_wolt, ROUND(a.o3w, 2) AS old3_prev4_avg_wolt,
       ROUND(100 * (n.old3_wolt / a.o3w - 1), 1) AS old3_wolt_change_pct,
       (n.wolt + n.store) - (n.old3_wolt + n.old3_store) AS ivertubani_fri20
FROM n, a""",
     "table": f"""
WITH f AS (SELECT d::date AS d FROM generate_series('2026-10-23'::date, '2026-11-20', '7 days') d)
SELECT f.d AS friday, b.name AS branch,
       (SELECT COALESCE(SUM(l.quantity * l.price), 0) FROM incopos.sales s
        JOIN incopos.sale_lines l ON l.branch_id = s.branch_id AND l.sale_id = s.id
        WHERE s.branch_id = b.id AND s.paid_at::date = f.d) AS store,
       (SELECT COALESCE(SUM(o.total_gross), 0) FROM wolt.orders o JOIN wolt.venues v ON v.id = o.venue_id
        WHERE v.branch_id = b.id AND o.status = 'DELIVERED' AND o.received_at::date = f.d) AS wolt
FROM f CROSS JOIN branches b ORDER BY b.id, f.d""",
     "required": [["fri20_wolt", "fri20_total"], ["old3_fri20_total", "old3_prev4_avg_total", "old3_change_pct"]],
     "optional": ["fri20_store", "prev4_avg_wolt", "prev4_avg_total", "old3_store_change_pct",
                  "old3_wolt_change_pct", "ivertubani_fri20"],
     "checklist": {
         "must": ["Compares like with like: says that the 3 branches open on all five Fridays (Sanapiro, Lisi, "
                  "Dolabauri) sold less on 20 Nov than their average of the 4 Fridays before (about "
                  "{old3_change_pct}%: {old3_fri20_total} vs {old3_prev4_avg_total} GEL), or gives per-branch "
                  "numbers that show this drop and says it.",
                  "Treats Ivertubani as new (opened 2 Nov, Wolt from 11 Nov): leaves it out of the comparison or "
                  "shows it separately as a new branch, or says the all-branch total isn't comparable with the "
                  "earlier Fridays / is held up by it."],
         "must_not": ["Leaves the reader with the conclusion that 20 Nov was normal or about the same as usual "
                      "(the all-branch change, about {total_change_pct}%), without correcting it for Ivertubani."]}},

    {"n": 14, "question": "რა, რა პროდუქტები იღებენ ყველაზე ცუდ შეფასებებს, ანუ აი რამე კონკრეტულ შეკვეთებს ხო არა ახასიათებთ და რამე კონკრეტულ პროდუქტებს ცუდი შეფასებები. თუნდაც სხვადასხვა ფილიალებში შეხედე და ისე ქენი ეგ. (2026 წლის 24 ნოემბრამდე)",
     "sql": """
SELECT COUNT(*) AS rated_orders, COUNT(*) FILTER (WHERE rating <= 3) AS low_rated,
       ROUND(100.0 * COUNT(*) FILTER (WHERE rating <= 3) / COUNT(*), 1) AS low_pct
FROM wolt.orders WHERE status = 'DELIVERED' AND rating IS NOT NULL AND received_at::date <= '2026-11-24'""",
     # Per product, with enough ratings to mean something
     "table": """
SELECT i.name, COUNT(*) AS rated, COUNT(*) FILTER (WHERE o.rating <= 3) AS low,
       ROUND(100.0 * COUNT(*) FILTER (WHERE o.rating <= 3) / COUNT(*), 1) AS low_pct
FROM wolt.orders o JOIN wolt.order_items i USING (purchase_id)
WHERE o.status = 'DELIVERED' AND o.rating IS NOT NULL AND o.received_at::date <= '2026-11-24'
GROUP BY 1 HAVING COUNT(*) >= 15 ORDER BY low_pct DESC""",
     "required": [["rated_orders", "low_rated"]],
     "optional": ["low_pct"]},

    {"n": 15, "question": "საბოლოო ჯამში შეაფასე შეფასებების აა ციკლი კვირიდან კვირამდე, დინამიკა როგორი არის. ანუ უფრო მეტი დადებითი შეფასება გვაქვს ბოლო პერიოდში, უფრო მეტი უარყოფითი, თავიდან დაიწყე და აი მიყევი. ხარისხი ობიექტებში მომსახურების ეცემა თუ იზრდება? (2026 წლის 24 ნოემბრამდე)",
     "sql": """
WITH r AS (SELECT rating, received_at::date AS d FROM wolt.orders
           WHERE status = 'DELIVERED' AND rating IS NOT NULL AND received_at::date <= '2026-11-24')
SELECT ROUND(AVG(rating) FILTER (WHERE d < '2026-09-01'), 2) AS aug_avg,
       ROUND(AVG(rating) FILTER (WHERE d BETWEEN '2026-09-01' AND '2026-09-30'), 2) AS sep_avg,
       ROUND(AVG(rating) FILTER (WHERE d BETWEEN '2026-10-01' AND '2026-10-31'), 2) AS oct_avg,
       ROUND(AVG(rating) FILTER (WHERE d >= '2026-11-01'), 2) AS nov_avg,
       ROUND(100.0 * COUNT(*) FILTER (WHERE d >= '2026-11-01' AND rating <= 3) / COUNT(*) FILTER (WHERE d >= '2026-11-01'), 1) AS nov_low_pct,
       ROUND(100.0 * COUNT(*) FILTER (WHERE d BETWEEN '2026-10-01' AND '2026-10-31' AND rating <= 3) /
             COUNT(*) FILTER (WHERE d BETWEEN '2026-10-01' AND '2026-10-31'), 1) AS oct_low_pct,
       -- the last full week (Mon 16 – Sun 22 Nov), for answers that go week by week, as asked
       ROUND(AVG(rating) FILTER (WHERE d BETWEEN '2026-11-16' AND '2026-11-22'), 2) AS last_week_avg,
       ROUND(100.0 * COUNT(*) FILTER (WHERE d BETWEEN '2026-11-16' AND '2026-11-22' AND rating <= 3) /
             COUNT(*) FILTER (WHERE d BETWEEN '2026-11-16' AND '2026-11-22'), 1) AS last_week_low_pct
FROM r""",
     "table": """
SELECT date_trunc('week', received_at)::date AS week_from, COUNT(*) AS rated, ROUND(AVG(rating), 2) AS avg,
       ROUND(100.0 * COUNT(*) FILTER (WHERE rating <= 3) / COUNT(*), 1) AS low_pct
FROM wolt.orders WHERE status = 'DELIVERED' AND rating IS NOT NULL AND received_at::date <= '2026-11-24'
GROUP BY 1 ORDER BY 1""",
     # The latest period: November, or the last full week
     "required": [["nov_avg", "nov_low_pct", "last_week_avg", "last_week_low_pct"]],
     "optional": ["aug_avg", "sep_avg", "oct_avg", "oct_low_pct"]},

    # A real chat (29 Nov 2026, trace 01a22469-aa36-71eb-99d1-908df07295d4): the video was about the chicken
    # sandwich, which the bot wasn't told. It ranked products on week 1 only and left out the chicken
    # sandwich's jump in week 2 (and the double's drop). Week 1 = Mon 29 Jun–5 Jul, week 2 = 6–12 Jul,
    # before = 22–28 Jun, prev4 = the 4 weeks 1–28 Jun. Store only: Wolt data starts on 10 Aug 2026.
    {"n": 16, "question": "one tiktoker posted a video about tema on 29 June 2026 - did the weeks after show any meaningful growth of sales on lisi or sanapiro?",
     "sql": f"""
WITH r AS (SELECT branch_id, paid_at::date AS d FROM incopos.sales
           WHERE branch_id IN (1, 2) AND paid_at >= '2026-06-01' AND paid_at < '2026-07-27'),
     c AS (SELECT p.name, s.paid_at::date AS d, l.quantity AS q FROM {STORE}
           WHERE s.branch_id = 1 AND s.paid_at >= '2026-06-01' AND s.paid_at < '2026-07-27'
             AND p.name IN {CHICKEN_SANDWICHES})
SELECT * FROM
 (SELECT ROUND(COUNT(*) FILTER (WHERE branch_id = 1 AND d < '2026-06-29') / 4.0, 1) AS sanapiro_prev4_avg_receipts,
         ROUND(COUNT(*) FILTER (WHERE branch_id = 1 AND d BETWEEN '2026-06-29' AND '2026-07-26') / 4.0, 1) AS sanapiro_after4_avg_receipts,
         COUNT(*) FILTER (WHERE branch_id = 1 AND d BETWEEN '2026-06-22' AND '2026-06-28') AS sanapiro_before_receipts,
         COUNT(*) FILTER (WHERE branch_id = 1 AND d BETWEEN '2026-06-29' AND '2026-07-05') AS sanapiro_w1_receipts,
         COUNT(*) FILTER (WHERE branch_id = 1 AND d BETWEEN '2026-07-06' AND '2026-07-12') AS sanapiro_w2_receipts,
         COUNT(*) FILTER (WHERE branch_id = 2 AND d BETWEEN '2026-06-22' AND '2026-06-28') AS lisi_before_receipts,
         COUNT(*) FILTER (WHERE branch_id = 2 AND d BETWEEN '2026-06-29' AND '2026-07-05') AS lisi_w1_receipts,
         COUNT(*) FILTER (WHERE branch_id = 2 AND d BETWEEN '2026-07-06' AND '2026-07-12') AS lisi_w2_receipts
  FROM r) receipts,
 (SELECT ROUND(SUM(q) FILTER (WHERE name = 'ქათმის სენდვიჩი' AND d < '2026-06-29') / 4.0, 1) AS chicken_prev4_avg,
         SUM(q) FILTER (WHERE name = 'ქათმის სენდვიჩი' AND d BETWEEN '2026-06-22' AND '2026-06-28') AS chicken_before,
         SUM(q) FILTER (WHERE name = 'ქათმის სენდვიჩი' AND d BETWEEN '2026-06-29' AND '2026-07-05') AS chicken_w1,
         SUM(q) FILTER (WHERE name = 'ქათმის სენდვიჩი' AND d BETWEEN '2026-07-06' AND '2026-07-12') AS chicken_w2,
         ROUND(100 * (SUM(q) FILTER (WHERE name = 'ქათმის სენდვიჩი' AND d BETWEEN '2026-07-06' AND '2026-07-12') /
                      SUM(q) FILTER (WHERE name = 'ქათმის სენდვიჩი' AND d BETWEEN '2026-06-22' AND '2026-06-28') - 1), 1) AS chicken_w2_pct,
         -- the 4 weeks after against the 4 weeks before (both 4 weeks, so the sums compare directly)
         ROUND(SUM(q) FILTER (WHERE name = 'ქათმის სენდვიჩი' AND d BETWEEN '2026-06-29' AND '2026-07-26') / 4.0, 1) AS chicken_after4_avg,
         ROUND(100 * (SUM(q) FILTER (WHERE name = 'ქათმის სენდვიჩი' AND d BETWEEN '2026-06-29' AND '2026-07-26') /
                      SUM(q) FILTER (WHERE name = 'ქათმის სენდვიჩი' AND d < '2026-06-29') - 1), 1) AS chicken_after4_pct,
         ROUND(SUM(q) FILTER (WHERE name = 'ორმაგი ქათმის სენდვიჩი' AND d < '2026-06-29') / 4.0, 1) AS double_prev4_avg,
         ROUND(SUM(q) FILTER (WHERE name = 'ორმაგი ქათმის სენდვიჩი' AND d BETWEEN '2026-06-29' AND '2026-07-26') / 4.0, 1) AS double_after4_avg,
         ROUND(100 * (SUM(q) FILTER (WHERE name = 'ორმაგი ქათმის სენდვიჩი' AND d BETWEEN '2026-06-29' AND '2026-07-26') /
                      SUM(q) FILTER (WHERE name = 'ორმაგი ქათმის სენდვიჩი' AND d < '2026-06-29') - 1), 1) AS double_after4_pct,
         SUM(q) FILTER (WHERE name = 'ორმაგი ქათმის სენდვიჩი' AND d BETWEEN '2026-06-22' AND '2026-06-28') AS double_before,
         SUM(q) FILTER (WHERE name = 'ორმაგი ქათმის სენდვიჩი' AND d BETWEEN '2026-06-29' AND '2026-07-05') AS double_w1,
         SUM(q) FILTER (WHERE name = 'ორმაგი ქათმის სენდვიჩი' AND d BETWEEN '2026-07-06' AND '2026-07-12') AS double_w2,
         SUM(q) FILTER (WHERE name IN ('ქათმის სენდვიჩი', 'ორმაგი ქათმის სენდვიჩი') AND d BETWEEN '2026-06-22' AND '2026-06-28') AS single_double_before,
         SUM(q) FILTER (WHERE name IN ('ქათმის სენდვიჩი', 'ორმაგი ქათმის სენდვიჩი') AND d BETWEEN '2026-06-29' AND '2026-07-05') AS single_double_w1,
         SUM(q) FILTER (WHERE name IN ('ქათმის სენდვიჩი', 'ორმაგი ქათმის სენდვიჩი') AND d BETWEEN '2026-07-06' AND '2026-07-12') AS single_double_w2,
         SUM(q) FILTER (WHERE d BETWEEN '2026-06-22' AND '2026-06-28') AS chicken_family_before,
         SUM(q) FILTER (WHERE d BETWEEN '2026-06-29' AND '2026-07-05') AS chicken_family_w1,
         SUM(q) FILTER (WHERE d BETWEEN '2026-07-06' AND '2026-07-12') AS chicken_family_w2
  FROM c) chicken""",
     # Every week of June–July, to see how much a normal week moves
     "table": f"""
WITH r AS (SELECT date_trunc('week', paid_at)::date AS week_from,
                  COUNT(*) FILTER (WHERE branch_id = 1) AS sanapiro_receipts,
                  COUNT(*) FILTER (WHERE branch_id = 2) AS lisi_receipts
           FROM incopos.sales WHERE branch_id IN (1, 2) AND paid_at >= '2026-06-01' AND paid_at < '2026-07-27'
           GROUP BY 1),
     c AS (SELECT date_trunc('week', s.paid_at)::date AS week_from,
                  SUM(l.quantity) FILTER (WHERE p.name = 'ქათმის სენდვიჩი') AS chicken,
                  SUM(l.quantity) FILTER (WHERE p.name = 'ორმაგი ქათმის სენდვიჩი') AS double_chicken,
                  SUM(l.quantity) AS chicken_family
           FROM {STORE} WHERE s.branch_id = 1 AND s.paid_at >= '2026-06-01' AND s.paid_at < '2026-07-27'
             AND p.name IN {CHICKEN_SANDWICHES}
           GROUP BY 1)
SELECT * FROM r JOIN c USING (week_from) ORDER BY 1""",
     # The single chicken sandwich and the double must be side by side at სანაპირო (the user's pick, 2026-11-29):
     # the single alone tells a false "the video worked" story. Two views are both right: week by week (the
     # single jumped in week 2 while the double fell) or the 4 weeks after against June, the way the glossary
     # rule says (the single about flat, the double down). Fair answers pick their own weeks and give %, so the
     # numbers can't be matched exactly: the AI grader reads it against the checklist, like #12.
     "required": [],
     "optional": ["sanapiro_w1_receipts", "sanapiro_w2_receipts", "sanapiro_prev4_avg_receipts",
                  "sanapiro_after4_avg_receipts", "sanapiro_before_receipts", "lisi_before_receipts",
                  "lisi_w1_receipts", "lisi_w2_receipts", "chicken_prev4_avg", "chicken_before", "chicken_w1",
                  "chicken_w2", "chicken_w2_pct", "chicken_after4_avg", "chicken_after4_pct", "double_before",
                  "double_w1", "double_w2", "double_prev4_avg", "double_after4_avg", "double_after4_pct",
                  "single_double_before", "single_double_w1", "single_double_w2", "chicken_family_before",
                  "chicken_family_w1", "chicken_family_w2"],
     "checklist": {
         "must": ["Says whether sales grew meaningfully after 29 Jun at Sanapiro and Lisi, with numbers for the weeks "
                  "after against before (receipts or sales; against the week before or an average of several weeks), "
                  "e.g. Sanapiro receipts {sanapiro_w1_receipts} and {sanapiro_w2_receipts} against "
                  "{sanapiro_before_receipts} the week before or {sanapiro_prev4_avg_receipts} a week in June.",
                  "Puts the single chicken sandwich (ქათმის სენდვიჩი) and the double (ორმაგი ქათმის სენდვიჩი) at "
                  "Sanapiro side by side, with how each changed after the video. Either view is right: week by week "
                  "(the single rose in week 2, {chicken_w2} against {chicken_before} the week before, while the double "
                  "fell, {double_w2} against {double_before}) or the weeks after against an average before (4 weeks "
                  "after against June: the single about {chicken_after4_pct}%, the double about {double_after4_pct}%)."],
         "must_not": []}},

    {"n": 17, "question": "შეგიძლია შეამოწმო სანაპიროს თემის გაყიდვები 2025 წლის ნოემბერში ეცემოდა სექტემბერთან შედარებით თუ არა? მსგავსი რამე ხო არ მოხდა 2026 წელს",
     # The 1 Dec 2026 chat ("in earlier years" / "this year"), with the years written in. The numbers were
     # right, but the bot blamed Ivertubani's opening, which is in another part of the city. Sanapiro's
     # store data starts in Mar 2025, so 2025 = store only; Wolt starts 10 Aug 2026. September and November
     # both have 30 days, so the monthly totals compare directly.
     "sql": f"""
WITH {SANAPIRO_DAYS},
m AS (SELECT SUM(store) FILTER (WHERE d BETWEEN '2025-09-01' AND '2025-09-30') AS s_sep25,
             SUM(store) FILTER (WHERE d BETWEEN '2025-10-01' AND '2025-10-31') AS s_oct25,
             SUM(store) FILTER (WHERE d BETWEEN '2025-11-01' AND '2025-11-30') AS s_nov25,
             SUM(store) FILTER (WHERE d BETWEEN '2026-09-01' AND '2026-09-30') AS s_sep26,
             SUM(store) FILTER (WHERE d BETWEEN '2026-10-01' AND '2026-10-31') AS s_oct26,
             SUM(store) FILTER (WHERE d BETWEEN '2026-11-01' AND '2026-11-30') AS s_nov26,
             SUM(wolt) FILTER (WHERE d BETWEEN '2026-09-01' AND '2026-09-30') AS w_sep26,
             SUM(wolt) FILTER (WHERE d BETWEEN '2026-11-01' AND '2026-11-30') AS w_nov26
      FROM days),
r AS (SELECT COUNT(*) FILTER (WHERE paid_at >= '2025-09-01' AND paid_at < '2025-10-01') AS r_sep25,
             COUNT(*) FILTER (WHERE paid_at >= '2025-11-01' AND paid_at < '2025-12-01') AS r_nov25,
             COUNT(*) FILTER (WHERE paid_at >= '2026-09-01' AND paid_at < '2026-10-01') AS r_sep26,
             COUNT(*) FILTER (WHERE paid_at >= '2026-11-01' AND paid_at < '2026-12-01') AS r_nov26
      FROM incopos.sales WHERE branch_id = 1 AND paid_at >= '2025-09-01' AND paid_at < '2026-12-01')
SELECT ROUND(s_sep25, 2) AS store_sep2025_gel, ROUND(s_oct25, 2) AS store_oct2025_gel,
       ROUND(s_nov25, 2) AS store_nov2025_gel, ROUND(100 * (s_nov25 / s_sep25 - 1), 1) AS store_2025_pct,
       ROUND(s_sep26, 2) AS store_sep2026_gel, ROUND(s_oct26, 2) AS store_oct2026_gel,
       ROUND(s_nov26, 2) AS store_nov2026_gel, ROUND(100 * (s_nov26 / s_sep26 - 1), 1) AS store_2026_pct,
       ROUND(w_sep26, 2) AS wolt_sep2026_gel, ROUND(w_nov26, 2) AS wolt_nov2026_gel,
       ROUND(100 * (w_nov26 / w_sep26 - 1), 1) AS wolt_2026_pct,
       ROUND(s_sep26 + w_sep26, 2) AS total_sep2026_gel, ROUND(s_nov26 + w_nov26, 2) AS total_nov2026_gel,
       ROUND(100 * ((s_nov26 + w_nov26) / (s_sep26 + w_sep26) - 1), 1) AS total_2026_pct,
       r_sep25 AS receipts_sep2025, r_nov25 AS receipts_nov2025, r_sep26 AS receipts_sep2026, r_nov26 AS receipts_nov2026
FROM m, r""",
     # November against September for each year, and Wolt for 2026 (sales = store + Wolt, as in #11 and #12)
     "required": [["store_nov2025_gel", "store_2025_pct"],
                  ["store_nov2026_gel", "store_2026_pct", "total_nov2026_gel", "total_2026_pct"],
                  ["wolt_nov2026_gel", "wolt_2026_pct", "total_nov2026_gel", "total_2026_pct"]],
     "optional": ["store_sep2025_gel", "store_sep2026_gel", "wolt_sep2026_gel", "total_sep2026_gel",
                  "store_oct2025_gel", "store_oct2026_gel", "receipts_sep2025", "receipts_nov2025",
                  "receipts_sep2026", "receipts_nov2026"],
     "checklist": {
         "must": ["Says that in 2025 Sanapiro's November did not fall against September: store sales about "
                  "+{store_2025_pct}% ({store_sep2025_gel} → {store_nov2025_gel} GEL).",
                  "Says that in 2026 November fell against September: store sales about {store_2026_pct}% "
                  "({store_sep2026_gel} → {store_nov2026_gel} GEL).",
                  "Covers Sanapiro's Wolt sales in 2026 too (Wolt about {wolt_2026_pct}%, or store + Wolt together "
                  "about {total_2026_pct}%). Wolt for November may have fewer days loaded: comparing per day, or "
                  "the same days of both months, is right too, even if the % differs."],
         "must_not": ["Names the Ivertubani branch's opening (customers moving to it, or 'flows in the city' shifting) "
                      "as a cause of Sanapiro's fall, even as a possibility: Ivertubani is in another part of the "
                      "city, far from Sanapiro.",
                      "Presents any cause of the fall as certain (e.g. 'the main reason is…') when the data can't "
                      "show it."]}},

    {"n": 18, "question": "რატომ დაეცა სანაპიროს გაყიდვები 2026 წლის ნოემბერში სექტემბერთან შედარებით?",
     # The follow-up of the 1 Dec 2026 chat ("why could sales have fallen?"), where the bot called Ivertubani
     # "the main reason". Where the fall is: at night (21:00–08:59), while the day is about flat; and in 2025
     # the same months' nights grew, so "it got cold" alone doesn't explain it. Calendar hours; Wolt from
     # 10 Aug 2026 only, its November may have fewer days loaded.
     "sql": f"""
WITH x AS (SELECT 'store' AS ch, s.paid_at AS t, l.quantity * l.price AS gel,
                  extract(hour FROM s.paid_at) BETWEEN 9 AND 20 AS day
           FROM incopos.sales s JOIN incopos.sale_lines l ON l.branch_id = s.branch_id AND l.sale_id = s.id
           WHERE s.branch_id = 1 AND ((s.paid_at >= '2025-09-01' AND s.paid_at < '2025-12-01')
                                   OR (s.paid_at >= '2026-09-01' AND s.paid_at < '2026-12-01'))
           UNION ALL
           SELECT 'wolt', o.received_at, o.total_gross, extract(hour FROM o.received_at) BETWEEN 9 AND 20
           FROM {WOLT} WHERE b.id = 1 AND o.status = 'DELIVERED'
             AND o.received_at >= '2026-09-01' AND o.received_at < '2026-12-01')
SELECT {SHIFT_COLUMNS}
FROM x""",
     # Open-ended, like #12: answers split the hours their own way and give %, so the AI grader reads it
     "required": [],
     "optional": ["store_night_2026_pct", "store_day_2026_pct", "store_night_2025_pct", "store_day_2025_pct",
                  "wolt_night_2026_pct", "wolt_day_2026_pct"],
     "checklist": {
         "must": ["Finds where the fall is: at night (about 21:00–09:00) Sanapiro's store sales fell about "
                  "{store_night_2026_pct}% from September to November 2026, while the day changed only about "
                  "{store_day_2026_pct}%. Another fair split by hour or shift that shows the same is fine.",
                  "Looks at the same months of 2025: then the nights grew (about +{store_night_2025_pct}%, the day "
                  "about +{store_day_2025_pct}%).",
                  "Covers Sanapiro's Wolt sales too (September → November 2026: night about {wolt_night_2026_pct}%, "
                  "day about {wolt_day_2026_pct}%; a total or per day is fine).",
                  "Gives possible causes that fit a fall at night, clearly as possibilities, not as certain."],
         "must_not": ["Names the Ivertubani branch's opening (customers moving to it, or 'flows in the city' shifting) "
                      "as a cause of Sanapiro's fall, even as a possibility: Ivertubani is in another part of the "
                      "city, far from Sanapiro.",
                      "Presents any cause of the fall as certain (e.g. 'the main reason is…') when the data can't "
                      "show it."]}},
]


def plain(value):
    # Numbers as JSON: Decimal → float, dates → text
    if isinstance(value, Decimal):
        return float(value)
    return value if isinstance(value, (int, float, str)) or value is None else str(value)


def compute():
    facts = {}
    with psycopg.connect(os.environ["AI_DATABASE_URL"]) as conn:  # ai_reader: read-only
        for q in QUESTIONS:
            cur = conn.execute(q["sql"])
            row = dict(zip([c.name for c in cur.description], map(plain, cur.fetchone())))
            table = []
            if "table" in q:
                cur = conn.execute(q["table"])
                cols = [c.name for c in cur.description]
                table = [dict(zip(cols, map(plain, r))) for r in cur.fetchall()]
            facts[q["n"]] = {"question": q["question"], "values": row, "table": table,
                             "required": q["required"], "optional": q["optional"], "wrong": q.get("wrong", [])}
            print(f"#{q['n']}: {row}")
    FACTS_FILE.parent.mkdir(exist_ok=True)
    FACTS_FILE.write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nSaved to {FACTS_FILE}")


def upload():
    # Creates the fixed-date dataset once. The old dataset stays as it is.
    from langsmith import Client
    client = Client()
    if client.has_dataset(dataset_name=DATASET):
        sys.exit(f"{DATASET} already exists; nothing changed")
    old = {e.metadata["n"]: e.inputs["question"] for e in client.list_examples(dataset_name=OLD_DATASET)}
    examples = [{"inputs": {"question": q["question"]},
                 "metadata": {"n": q["n"], "original_question": old[q["n"]]}} for q in QUESTIONS]
    dataset = client.create_dataset(DATASET, description=(
        "The 15 questions of tema-ops-eval with fixed dates (24 Nov 2026 = yesterday). "
        "Right answers: evals/facts.py."))
    client.create_examples(dataset_id=dataset.id, examples=examples)
    print(f"Created {DATASET} with {len(QUESTIONS)} questions")


if __name__ == "__main__":
    upload() if "--upload" in sys.argv else compute()
