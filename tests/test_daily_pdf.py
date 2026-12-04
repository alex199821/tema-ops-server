"""The daily report PDF, on made-up numbers (the repo is public: no real sales here)."""
import datetime

from test_daily_flags import L, S, numbers

from tema_ops.daily_report import pdf
from tema_ops.daily_report.flags import find


def test_numbers_are_written_like_the_style_guide():
    assert pdf.money(13384.5) == "13 385 ₾"  # half up, not Python's half to even
    assert pdf.count(1240) == "1 240"
    assert pdf.average(22.2766) == "22.28 ₾"


def test_changes_are_signed_and_under_1_percent_is_flat():
    assert pdf.change(-8.43) == {"text": "−8.4%", "dir": "Down"}
    assert pdf.change(66.37) == {"text": "+66.4%", "dir": "Up"}
    assert pdf.change(-0.4) == {"text": "−0.4%", "dir": "Flat"}
    assert pdf.change(0.0) == {"text": "0.0%", "dir": "Flat"}
    assert pdf.change(None) is None


def test_the_title_and_the_compared_days():
    assert pdf.capitals("30 ნოემბერი") == "30 ᲜᲝᲔᲛᲑᲔᲠᲘ"
    days = [datetime.date(2026, 11, 2), datetime.date(2026, 11, 9), datetime.date(2026, 11, 16), datetime.date(2026, 11, 23)]
    assert pdf.days_text(days) == "2, 9, 16, 23 ნოემბერი 2026"
    days = [datetime.date(2026, 12, 15), datetime.date(2026, 12, 22), datetime.date(2026, 12, 29), datetime.date(2027, 1, 5)]
    assert pdf.days_text(days) == "15, 22, 29 დეკემბერი 2026, 5 იანვარი 2027"


def test_a_change_line_has_its_numbers_and_coloured_percent():
    day = numbers(revenue={S: 1500.0})  # სანაპირო sells 1 500 ₾ instead of 2 000 ₾
    flag = next(f for f in find(day) if f["kind"] == "store")
    line = pdf.flag_line(flag, day)
    assert "".join(t for t, _ in line["parts"]) == "სანაპირო: გაყიდვები −25.0% — 1 500 ₾ (ჩვეულებრივ: 2 000 ₾)."
    assert ("−25.0%", "down") in line["parts"] and not line["warning"]


def test_closed_hours_are_a_warning_line():
    day = numbers(empty_hours={L: range(13, 21)})
    flag = next(f for f in find(day) if f["kind"] == "closed")
    line = pdf.flag_line(flag, day)
    assert line["warning"] and "".join(t for t, _ in line["parts"]).startswith("ლისი: 13:00–21:00 ფილიალი არ მუშაობდა")


def test_products_go_to_the_table_or_the_line_under_it():
    day = numbers()
    sections = {s["title"]: s for s in pdf.product_sections(day)}
    assert [r["name"] for r in sections["მზა პროდუქცია"]["rows"]] == ["როლი"]  # 180 a day: a row
    assert [r["name"] for r in sections["ნაყიდი სასმელები"]["rows"]] == ["კოკა კოლა 0,500"]
    assert sections["ნაყიდი სასმელები"]["note"] == pdf.BOUGHT_NOTE
    assert [r["name"] for r in sections["თემას სასმელები"]["rows"]] == ["ფრეში"]  # Tema's own, not bought-in


def test_the_total_is_store_plus_wolt_in_its_own_block():
    # made-up day: 3 branches × (2 000 ₾, 96 receipts) in the store, 2 × (900 ₾, 30 orders) on Wolt
    revenue, receipts = pdf.context(numbers())["total"]
    assert revenue["label"] == "სულ შემოსავალი · ფილიალები + Wolt"
    assert (revenue["value"], revenue["second"]["value"]) == ("7 800 ₾", "5 800 ₾")  # second: without the new one
    assert (receipts["value"], receipts["second"]["value"]) == ("348", "252")  # Wolt orders count as receipts


def test_black_and_white_pages():
    day = numbers()
    assert "background: #181717" in pdf.html(day, dark=True)
    assert "background: #FFFFFF" in pdf.html(day, dark=False)


def test_the_pdf_is_written(tmp_path):
    out = pdf.render(numbers(), tmp_path / "day.pdf")
    assert out.read_bytes().startswith(b"%PDF")


def test_a_weeks_average_rating_gets_a_line_chart():
    week = {"period": {"kind": "week"}, "wolt": {"ratings": {
        "periods": [{"start": f"2026-10-{d:02d}", "average": a} for d, a in ((5, 4.6), (12, 3.9), (19, 4.75))],
        "normal": 4.5}}}
    chart = pdf.ratings_chart(week, pdf.COLORS[False])
    assert chart["title"] == "Wolt-ის საშუალო შეფასება კვირების მიხედვით"
    assert chart["note"].startswith("ჩვეულებრივ: 4.50. ")
    svg = chart["svg"]
    assert svg.startswith("<svg") and ">19.10<" in svg and ">4.75<" in svg  # this week labelled
    assert ">3.5<" in svg and ">5<" in svg  # a week under 4★ moves the bottom down
    assert pdf.ratings_chart({"wolt": {}}, pdf.COLORS[False]) is None  # a day: no chart
