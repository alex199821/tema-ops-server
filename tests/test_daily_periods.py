"""The weekly and monthly report's extra parts (day and night, the 8-period trend), on made-up numbers
(the repo is public: no real sales here)."""
import datetime

import pytest
from test_daily_flags import numbers as a_day

from tema_ops.daily_report import pdf
from tema_ops.daily_report.periods import per_span, shifts, whole

D = datetime.date
WEEKS = [(D(2026, 10, 26) + datetime.timedelta(weeks=k), D(2026, 11, 2) + datetime.timedelta(weeks=k)) for k in range(5)]


def test_day_and_night_against_their_normal():
    # ა: 700 ₾ by day and 300 ₾ by night every week, this week only 150 by night;
    # ბ (new, 2 normal weeks): 200 by day, 100 by night, the same this week
    rows = [(1, s, False, 700.0) for s, _ in WEEKS] + [(1, s, True, 300.0) for s, _ in WEEKS[:-1]]
    rows += [(1, WEEKS[-1][0], True, 150.0)]
    rows += [(2, s, night, v) for s, _ in WEEKS[2:] for night, v in ((False, 200.0), (True, 100.0))]
    out = {"store": {"branches": {"ა": {}, "ბ": {}}}, "new_branches": ["ბ"],
           "branches": {"ა": {"id": 1, "store_normal_days": [str(s) for s, _ in WEEKS[:-1]]},
                        "ბ": {"id": 2, "store_normal_days": [str(s) for s, _ in WEEKS[2:-1]]}}}
    part = shifts(rows, WEEKS, out)
    assert part["branches"]["ა"]["day"] == {"today": 700.0, "normal": 700.0, "change": 0.0}
    assert part["branches"]["ა"]["night"] == {"today": 150.0, "normal": 300.0, "change": -50.0}
    assert part["total_without_new"]["night"]["change"] == -50.0  # like with like: ა only
    assert part["total"]["night"]["change"] == pytest.approx(-37.5)  # 250 against 400
    assert pdf.shift_cells(part["branches"]["ა"]) == ["700 ₾", {"text": "0.0%", "dir": "Flat"},
                                                      "150 ₾", {"text": "−50.0%", "dir": "Down"}]


def test_the_trend_per_period_from_the_first_whole_one():
    months = [(D(2026, 9, 1), D(2026, 10, 1)), (D(2026, 10, 1), D(2026, 11, 1))]
    daily = {(1, D(2026, 9, 15)): 300.0, (1, D(2026, 10, 10)): 310.0, (2, D(2026, 10, 20)): 100.0}
    trend = per_span(daily, months, {1: D(2026, 8, 1), 2: D(2026, 9, 3)}, {1: "ა", 2: "ბ", 3: "გ"})
    assert trend["ა"] == [pytest.approx(310.0), 310.0]  # September scaled to October's 31 days
    assert trend["ბ"] == [None, 100.0]  # opened 3 Sep: September isn't a whole month
    assert "გ" not in trend  # no data yet


def test_the_trend_charts_share_one_scale():
    week = {"period": {"kind": "week"}, "new_branches": [],
            "branches": {"ა": {"id": 1}, "ბ": {"id": 2}, "გ": {"id": 3}},
            "trend": {"periods": ["2026-11-02", "2026-11-09", "2026-11-16", "2026-11-23"],
                      "store": {"ა": [1000.0, 1100.0, 900.0, 800.0], "ბ": [None, None, 500.0, 500.0],
                                "გ": [None, None, None, 400.0]}}}
    trend = pdf.trend_charts(week, "store", pdf.COLORS[False])
    assert trend["title"] == "შემოსავალი ადგილზე, ბოლო 4 კვირა"
    assert [ch["name"] for ch in trend["charts"]] == ["ა", "ბ"]  # გ has 1 week only
    assert trend["charts"][0]["ends"] == "1 000 ₾ → 800 ₾"
    assert "±20%" in trend["note"]
    svg = trend["charts"][0]["svg"]
    assert ">02.11<" in svg and ">23.11<" in svg and ">09.11<" not in svg  # only the ends labelled
    assert ">800<" in svg and ">1 000<" in svg  # the grid at round values (760–1 140: every 200)
    assert pdf.nice_ticks(2700, 4050) == [3000, 4000]
    assert pdf.nice_ticks(3160, 4740) == [3500, 4000, 4500]  # never one value alone
    assert pdf.trend_charts(a_day(), "store", pdf.COLORS[False]) is None  # a day: no trend
    assert pdf.context(a_day())["shift_rows"] == []  # nor day and night


def test_the_total_trend_is_store_plus_wolt_with_and_without_the_new_branch():
    weeks = WEEKS[-2:]
    store = {(1, weeks[0][0]): 1000.0, (1, weeks[1][0]): 900.0, (2, weeks[1][0]): 300.0}  # 2 = new
    wolt = {(1, weeks[0][0]): 200.0, (1, weeks[1][0]): 100.0}
    assert whole([store, wolt], weeks, None) == [1200.0, 1300.0]
    assert whole([store, wolt], weeks, None, {2}) == [1200.0, 1000.0]
    assert whole([store, wolt], weeks, weeks[1][0]) == [None, 1300.0]  # before the Wolt data: no total
    week = {"period": {"kind": "week"}, "new_branches": ["ბ"], "branches": {},
            "trend": {"periods": [str(s) for s, _ in weeks],
                      "total": {"all": [1200.0, 1300.0], "without_new": [1200.0, 1000.0]}}}
    trend = pdf.trend_charts(week, "total", pdf.COLORS[False])
    assert trend["title"] == "სულ შემოსავალი · ფილიალები + Wolt, ბოლო 2 კვირა"
    assert [(ch["name"], ch["ends"]) for ch in trend["charts"]] == [("სულ, ყველა ფილიალი", "1 200 ₾ → 1 300 ₾"),
                                                                    ("სულ, ბ გარეშე", "1 200 ₾ → 1 000 ₾")]
