"""The WhatsApp template and its fill-ins, on made-up numbers. No Meta call here."""
import re

from tema_ops.daily_report.send import NO_RATINGS, body, template
from tema_ops.daily_report.text import message


def day(lines, good=4, bad=()):
    return {"day": "2026-11-30", "message_lines": lines,
            "wolt": {"branches": {"სანაპირო": {}}, "total": {"good": good}, "bad_ratings": list(bad)}}


def filled(name, fills, kind=None):
    changes = 0 if name.endswith("_quiet") else int(name.rsplit("_", 1)[1])
    return re.sub(r"\{\{(\d+)\}\}", lambda m: fills[int(m.group(1)) - 1], body(changes, kind))


def test_the_template_with_its_fill_ins_is_exactly_the_message():
    bad = [{"branch": "სანაპირო", "time": "14:32", "rating": 2, "comment": "", "tags": []}]
    for lines in ([], ["ერთი"], ["ერთი", "ორი", "სამი"], ["ა", "ბ", "გ", "დ", "ე"]):
        numbers = day(lines, bad=bad if lines else ())
        name, fills = template(numbers)
        assert name == ("daily_report_quiet" if not lines else f"daily_report_{len(lines)}")
        assert filled(name, fills) == message(numbers, lines)


def test_fill_ins_are_never_empty_and_have_no_line_breaks():
    name, fills = template(day([], good=0))  # a quiet day without any rating
    assert name == "daily_report_quiet" and fills[1] == NO_RATINGS
    for lines in ([], ["ერთი", "ორი"]):
        for f in template(day(lines))[1]:
            assert f.strip() and "\n" not in f


def test_weekly_and_monthly_templates_are_exactly_their_messages():
    for kind, start, end in (("week", "2026-11-23", "2026-11-29"), ("month", "2026-11-01", "2026-11-30")):
        for lines in ([], ["ერთი", "ორი"]):
            numbers = {**day(lines), "period": {"kind": kind, "start": start, "end": end}}
            name, fills = template(numbers)
            assert name.startswith({"week": "weekly_report_", "month": "monthly_report_"}[kind])
            assert filled(name, fills, kind) == message(numbers, lines)
