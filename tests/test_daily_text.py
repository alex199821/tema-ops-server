"""The daily WhatsApp message and the check of Gemini's lines, on made-up numbers. No Gemini call here:
a fake model stands in for it."""
from types import SimpleNamespace

from tema_ops.daily_report.text import ATTACHED, CLOSING, INTRO, ai_lines, check, facts, message, stars, versus

FLAGS = [{"kind": "closed", "branch": "სანაპირო", "hours": [[13, 21]], "change": -37.6, "wolt_change": None,
          "weight": 1e12, "key": None},
         {"kind": "product", "product": "ლატე", "where": "all", "change": 66.4, "today": 47, "normal": 28.2,
          "weight": 300, "key": ["product", "ლატე", True]}]


def day(good=4, bad=(), wolt=True):
    return {"day": "2026-11-30",
            "wolt": {"branches": {"სანაპირო": {}} if wolt else {}, "total": {"good": good}, "bad_ratings": list(bad)}}


class FakeModel:
    def __init__(self, text):
        self.text = text

    def invoke(self, messages):
        return SimpleNamespace(text=self.text)


def test_a_quiet_day():
    assert message(day(), []).split("\n") == [
        "თემა · 30 ნოემბერი 2026, ორშაბათი", "", "✅ ყველა ფილიალი სტაბილურია.", "⭐ 4 დადებითი შეფასება", "", ATTACHED, "", CLOSING]


def test_a_day_with_changes_and_a_bad_rating():
    bad = [{"branch": "სანაპირო", "time": "14:32", "rating": 2, "comment": "როლი ცივი იყო", "tags": []}]
    assert message(day(good=2, bad=bad), ["ერთი", "ორი"]).split("\n") == [
        "თემა · 30 ნოემბერი 2026, ორშაბათი", "", INTRO, "",
        "⚠️ 2 ცვლილება:", "1. ერთი", "2. ორი", "",
        "⭐ Wolt: 1 ცუდი შეფასება — სანაპირო, 2★, „როლი ცივი იყო“", "ასევე იყო 2 დადებითი შეფასება", "",
        "დანარჩენი სტაბილურია ✅", "% — წინა 4 კვირის იმავე დღის საშუალოსთან შედარებით", "", ATTACHED, "", CLOSING]


def test_a_day_before_wolt_data():
    assert "⭐ Wolt: ამ დღის მონაცემები არ გვაქვს" in message(day(wolt=False), [])


def test_the_check_takes_a_good_line_and_refuses_made_up_numbers():
    latte = facts(FLAGS)[1]
    assert check("ლატე ყველა ფილიალში +66%-ით მეტი გაიყიდა", latte) is None
    assert check("ლატე ყველა ფილიალში +66%-ით მეტი, 47-ის ნაცვლად 28", latte) is not None  # never given these
    assert check("ლატე ყველა ფილიალში +70%-ით მეტი გაიყიდა", latte) is not None  # a number it made up
    assert check("ლატე ყველა ფილიალში 66%-ით ნაკლები", latte) is not None  # lost the sign: "+66%" missing
    assert check("ლატე\n+66%", latte) is not None


def test_good_lines_from_gemini_are_used():
    model = FakeModel('{"lines": ["სანაპირო 13:00–21:00 არ მუშაობდა, გაყიდვები −38%", "ლატე ყველა ფილიალში +66%"]}')
    lines, _ = ai_lines(FLAGS, model)
    assert lines == ["სანაპირო 13:00–21:00 არ მუშაობდა, გაყიდვები −38%", "ლატე ყველა ფილიალში +66%"]


def test_one_bad_line_gives_the_whole_code_message_never_a_mix():
    model = FakeModel('{"lines": ["სანაპირო 13:00–21:00 არ მუშაობდა, გაყიდვები −38%", "ლატე +80%"]}')
    lines, notes = ai_lines(FLAGS, model)
    assert lines == [facts(FLAGS)[0]["plain"], facts(FLAGS)[1]["plain"]]
    assert any("line 2" in n for n in notes)


def test_an_answer_that_isnt_json_gives_all_code_lines():
    lines, notes = ai_lines(FLAGS, FakeModel("sorry"))
    assert lines == [facts(FLAGS)[0]["plain"], facts(FLAGS)[1]["plain"]]
    assert notes[0].startswith("Gemini failed")


def test_a_weeks_average_rating_is_told_against_its_normal():
    # made-up week: 50 ratings, 4 of them bad, 4.7★ on average; usually 4.5★
    week = {"average": 4.7, "rated": 50, "bad": 4}
    wolt = {"branches": {"ა": {}}, "total": {"good": 46}, "bad_ratings": [],
            "ratings": {"periods": [{"average": 4.5, "rated": 40, "bad": 6}, week], "normal": 4.5}}
    assert stars(wolt, False, counted=True) == ["⭐ Wolt-ის საშუალო შეფასება: 4.70 (ჩვეულებრივ 4.50) — უკეთესი",
                                                "ცუდი შეფასება: 4 (სულ 50 შეფასებიდან), სია PDF-ში"]
    assert stars(wolt, True, counted=True) == ["⭐ Wolt-ის საშუალო შეფასება: 4.70 (ჩვეულებრივ 4.50) — უკეთესი"]
    week["bad"] = 0
    assert stars(wolt, False, counted=True)[1] == "ცუდი შეფასება არ ყოფილა (სულ 50 შეფასება)"
    assert versus(4.62, 4.6) == "4.62 (ჩვეულებრივ 4.60) — იგივე"  # a couple of ratings: the same
    assert versus(4.4, 4.6).endswith("— უარესი")
