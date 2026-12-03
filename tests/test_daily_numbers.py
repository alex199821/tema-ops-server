"""The daily report's rules, on made-up numbers (the repo is public: no real sales here)."""
import datetime

from tema_ops.daily_report.day_numbers import compute, empty_hours, months_before, normal_days

D = datetime.date
DAY = D(2026, 11, 30)  # a Monday
OLD, NEW = 1, 2


def raw(**changes):
    """Two branches: OLD (open for years, closed on 16 Nov) and NEW (opened 9 Nov)."""
    data = {
        "branches": {OLD: "ძველი", NEW: "ახალი"},
        "first_store": {OLD: D(2024, 1, 1), NEW: D(2026, 11, 9)},
        "first_wolt": {OLD: D(2024, 1, 1)},
        "receipts": {(OLD, D(2026, 11, 2)): 100, (OLD, D(2026, 11, 9)): 100, (OLD, D(2026, 11, 23)): 100,
                     (OLD, DAY): 90,
                     (NEW, D(2026, 11, 9)): 10, (NEW, D(2026, 11, 16)): 40, (NEW, D(2026, 11, 23)): 60, (NEW, DAY): 75},
        "revenue": {(OLD, D(2026, 11, 2)): 2000.0, (OLD, D(2026, 11, 9)): 2000.0, (OLD, D(2026, 11, 23)): 2000.0,
                    (OLD, DAY): 1800.0,
                    (NEW, D(2026, 11, 9)): 200.0, (NEW, D(2026, 11, 16)): 800.0, (NEW, D(2026, 11, 23)): 1200.0,
                    (NEW, DAY): 1500.0},
        "hours": {},
        "units": {(OLD, D(2026, 11, 2), "როლი"): 30.0, (OLD, D(2026, 11, 23), "როლი"): 30.0, (OLD, DAY, "როლი"): 20.0},
        "groups": {"როლი": {"მზა პროდუქცია": 80.0}},
        "wolt": {(OLD, d): (30, 900.0, 3, 0) for d in normal_days(DAY)} | {(OLD, DAY): (24, 720.0, 2, 1)},
        "bad_ratings": [(OLD, "14:32", 2, "ცივი იყო", ["COMMENT", "TEXTURE"])],
    }
    data.update(changes)
    return data


def test_normal_days_are_the_same_weekday_in_the_4_weeks_before():
    assert normal_days(DAY) == [D(2026, 11, 2), D(2026, 11, 9), D(2026, 11, 16), D(2026, 11, 23)]


def test_a_closed_day_is_not_a_normal_day():
    out = compute(raw(), DAY)
    assert out["branches"]["ძველი"]["store_normal_days"] == ["2026-11-02", "2026-11-09", "2026-11-23"]
    assert out["store"]["branches"]["ძველი"]["revenue"]["normal"] == 2000.0
    assert round(out["store"]["branches"]["ძველი"]["revenue"]["change"], 1) == -10.0


def test_the_opening_day_is_not_a_normal_day():
    out = compute(raw(), DAY)
    assert out["branches"]["ახალი"]["store_normal_days"] == ["2026-11-16", "2026-11-23"]
    assert out["store"]["branches"]["ახალი"]["revenue"]["normal"] == 1000.0  # not (200 + 800 + 1200) / 3


def test_a_new_branch_gives_a_second_total_without_it():
    out = compute(raw(), DAY)
    assert out["new_branches"] == ["ახალი"]
    store = out["store"]
    assert store["total"]["revenue"]["today"] == 3300.0 and store["total"]["revenue"]["normal"] == 3000.0
    assert store["total_without_new"]["revenue"]["today"] == 1800.0
    assert round(store["total_without_new"]["revenue"]["change"], 1) == -10.0
    assert round(store["total_without_new"]["avg_receipt"]["today"], 2) == 20.0


def test_no_second_total_when_no_branch_is_new():
    out = compute(raw(first_store={OLD: D(2024, 1, 1), NEW: D(2026, 9, 1)}), DAY)
    assert out["new_branches"] == [] and out["store"]["total_without_new"] is None


def test_a_brand_new_branch_counts_as_0_before_in_the_all_branches_total():
    # NEW opened yesterday: nothing to compare it with. The all-branches total shows Tema's whole growth
    # (NEW counts as 0 before); the total without new stays like with like.
    out = compute(raw(first_store={OLD: D(2024, 1, 1), NEW: D(2026, 11, 29)}), DAY)
    new, old = out["store"]["branches"]["ახალი"]["revenue"], out["store"]["branches"]["ძველი"]["revenue"]
    assert new["change"] is None
    total = out["store"]["total"]["revenue"]
    assert total["normal"] == old["normal"] and total["today"] == old["today"] + new["today"]
    assert out["store"]["total_without_new"]["revenue"]["change"] == old["change"]


def test_a_product_counts_0_on_an_open_day_it_did_not_sell():
    out = compute(raw(), DAY)
    roll = out["products"][0]["branches"]["ძველი"]
    assert roll["normal"] == 20.0  # (30 + 0 + 30) / 3: not sold on 9 Nov, but the branch was open


def test_empty_hours_are_merged_into_one_run():
    normal = {13: 15.0, 14: 14.0, 15: 2.0, 16: 9.0}
    assert empty_hours("ძველი", {}, normal) == [
        {"branch": "ძველი", "from": 13, "to": 15, "normal_receipts": 29.0},
        {"branch": "ძველი", "from": 16, "to": 17, "normal_receipts": 9.0}]


def test_a_day_without_receipts_is_missing_not_a_gap():
    out = compute(raw(receipts=raw()["receipts"] | {(OLD, DAY): 0}), DAY)
    assert {"branch": "ძველი", "source": "store"} in out["missing"]


def test_wolt_totals_and_bad_ratings():
    out = compute(raw(), DAY)
    assert out["wolt"]["total"]["orders"]["today"] == 24 and out["wolt"]["total"]["bad"] == 1
    assert out["wolt"]["bad_ratings"] == [{"branch": "ძველი", "time": "14:32", "rating": 2, "comment": "ცივი იყო",
                                           "tags": ["TEXTURE"]}]  # COMMENT is left out: the comment is there anyway


def test_months_before():
    assert months_before(DAY, 2) == D(2026, 9, 30)
    assert months_before(D(2026, 4, 30), 2) == D(2026, 2, 28)
    assert months_before(D(2026, 1, 15), 2) == D(2025, 11, 15)
