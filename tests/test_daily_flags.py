"""The daily report's flag rules, on made-up numbers (the repo is public: no real sales here)."""
import datetime

from tema_ops.daily_report.day_numbers import compute, normal_days
from tema_ops.daily_report.flags import describe, find

D = datetime.date
DAY = D(2026, 11, 30)
S, L, N = 1, 2, 3  # two old branches and a new one (opened 9 Nov)
PRICE = {"როლი": 15.0, "კოკა კოლა 0,500": 2.5, "ფრეში": 8.0}
GROUP = {"როლი": "მზა პროდუქცია", "კოკა კოლა 0,500": "გამაგრილებელი სასმელები", "ფრეში": "გამაგრილებელი სასმელები"}
USUAL = {"როლი": 60, "კოკა კოლა 0,500": 30, "ფრეში": 10}  # a day, per branch


def numbers(revenue=(), units=(), wolt=(), empty_hours=()):
    """A quiet day: every branch exactly as usual. The arguments change only the day itself:
    revenue {branch: ₾}, units {(branch, product): n}, wolt {branch: (orders, ₾)}, empty_hours {branch: [hours]}."""
    raw = {"branches": {S: "სანაპირო", L: "ლისი", N: "ახალი"},
           "first_store": {S: D(2024, 1, 1), L: D(2024, 1, 1), N: D(2026, 11, 9)},
           "first_wolt": {S: D(2024, 1, 1), L: D(2024, 1, 1)},
           "receipts": {}, "revenue": {}, "hours": {}, "units": {}, "product_revenue": {},
           "groups": {n: {g: 1.0} for n, g in GROUP.items()}, "wolt": {}, "bad_ratings": []}
    for b in (S, L, N):
        for d in [*normal_days(DAY), DAY]:
            if b == N and d < D(2026, 11, 16):
                continue
            raw["receipts"][(b, d)], raw["revenue"][(b, d)] = 96, 2000.0
            for h in range(24):
                raw["hours"][(b, d, h)] = 4
            for name, n in USUAL.items():
                raw["units"][(b, d, name)], raw["product_revenue"][(b, d, name)] = float(n), n * PRICE[name]
            if b != N:
                raw["wolt"][(b, d)] = (30, 900.0, 2, 0)
    for b, v in dict(revenue).items():
        raw["revenue"][(b, DAY)] = v
    for (b, name), n in dict(units).items():
        raw["units"][(b, DAY, name)] = float(n)
    for b, (orders, paid) in dict(wolt).items():
        raw["wolt"][(b, DAY)] = (orders, paid, 2, 0)
    for b, hours in dict(empty_hours).items():
        for h in hours:
            raw["hours"][(b, DAY, h)] = 0
    return compute(raw, DAY)


def kinds(flags):
    return [f["kind"] for f in flags]


def test_a_usual_day_has_no_flags():
    assert find(numbers()) == []


def test_a_branch_down_20_percent_is_flagged_18_is_not():
    assert kinds(find(numbers(revenue={S: 1600.0}))) == ["store"]
    assert find(numbers(revenue={S: 1640.0})) == []


def test_the_whole_chain_down_10_percent_is_a_line_even_when_no_branch_reaches_20():
    # old branches: 2 × (2 000 store + 900 Wolt) = 5 800 ₾ normal; both stores −17.5% -> 5 100 ₾, −12%
    flags = find(numbers(revenue={S: 1650.0, L: 1650.0}))
    assert kinds(flags) == ["total"]
    assert describe(flags[0]) == "სულ (ფილიალები + Wolt), ახალი გარეშე — შემოსავალი ნაკლები (−12%)"
    assert find(numbers(revenue={S: 1750.0, L: 1750.0})) == []  # −8.6%


def test_the_total_counts_wolt_too():
    assert find(numbers(revenue={S: 1800.0, L: 1800.0})) == []  # stores −10%, Wolt as usual: −6.9%
    # stores −10% and Wolt −20% (orders −20%: not a Wolt line on its own): −13.1%
    flags = find(numbers(revenue={S: 1800.0, L: 1800.0}, wolt={S: (24, 720.0), L: (24, 720.0)}))
    assert kinds(flags) == ["total"]


def test_no_total_line_when_data_is_missing():
    # a branch's Wolt orders didn't come: the total would look like a drop that didn't happen
    flags = find(numbers(revenue={S: 1650.0, L: 1650.0}, wolt={S: (0, 0.0)}))
    assert "total" not in kinds(flags) and kinds(flags)[0] == "missing"


def test_a_new_branch_growing_is_not_flagged_but_dropping_is():
    assert find(numbers(revenue={N: 3000.0})) == []
    assert [(f["kind"], f["branch"]) for f in find(numbers(revenue={N: 1000.0}))] == [("store", "ახალი")]


def test_wolt_needs_25_percent_and_5_orders():
    assert kinds(find(numbers(wolt={S: (22, 660.0)}))) == ["wolt"]  # −27%, 8 orders
    assert find(numbers(wolt={S: (23, 690.0)})) == []  # −23%


def test_a_product_that_falls_with_the_whole_day_is_not_flagged():
    # both branches −40%, and so are their rolls: that is the day, not the product
    flags = find(numbers(revenue={S: 1200.0, L: 1200.0}, units={(S, "როლი"): 36, (L, "როლი"): 36}))
    assert "product" not in kinds(flags)
    # rolls −70% on a −40% day: the rolls themselves
    flags = find(numbers(revenue={S: 1200.0, L: 1200.0}, units={(S, "როლი"): 18, (L, "როლი"): 18}))
    roll = next(f for f in flags if f["kind"] == "product")
    assert roll["product"] == "როლი" and roll["where"] == "all"
    assert describe(roll) == "როლი — ყველა ფილიალში ნაკლები (−70%)"


def test_bought_in_drinks_are_never_flagged_but_tema_drinks_are():
    flags = find(numbers(units={(S, "კოკა კოლა 0,500"): 0, (S, "ფრეში"): 0}))
    assert [(f["kind"], f["product"]) for f in flags] == [("zero", "ფრეში")]
    assert describe(flags[0]) == "ფრეში — სანაპიროში არცერთი (ჩვეულებრივ 10)"


def test_closed_hours_come_first_with_the_sales_change_in_the_same_line():
    flags = find(numbers(revenue={S: 1500.0, L: 1700.0}, empty_hours={S: [13, 14, 15, 16]},
                         units={(S, "ფრეში"): 0}))
    assert kinds(flags)[0] == "closed"
    assert describe(flags[0]) == "სანაპირო — 13:00–17:00 არ მუშაობდა; გაყიდვები ნაკლები (−25%)"
    assert "store" not in kinds(flags)  # already in the closed line
    assert "zero" not in kinds(flags)  # a closed branch sells less of everything


def test_a_closed_branchs_wolt_drop_is_in_its_closed_line():
    # one event, one line: closed in the afternoon, so Wolt took no orders then either
    flags = find(numbers(revenue={S: 1500.0, L: 1700.0}, empty_hours={S: [13, 14, 15, 16]}, wolt={S: (20, 600.0)}))
    assert "wolt" not in kinds(flags)
    assert describe(flags[0]) == ("სანაპირო — 13:00–17:00 არ მუშაობდა; "
                                  "გაყიდვები ნაკლები (−25%), Wolt შეკვეთები ნაკლები (−33%)")
    # an open branch's Wolt drop still gets its own line
    assert kinds(find(numbers(wolt={L: (20, 600.0)}))) == ["wolt"]


def test_a_flag_shown_in_the_last_7_days_is_not_repeated():
    day = numbers(revenue={S: 1200.0, L: 1200.0}, units={(S, "როლი"): 18, (L, "როლი"): 18})
    assert "product" not in kinds(find(day, recent={("product", "როლი", False)}))


def test_the_biggest_change_in_lari_comes_first():
    flags = find(numbers(revenue={S: 1000.0, L: 1500.0}))  # −1 000 ₾ and −500 ₾
    assert [f["branch"] for f in flags if f["kind"] == "store"] == ["სანაპირო", "ლისი"]
