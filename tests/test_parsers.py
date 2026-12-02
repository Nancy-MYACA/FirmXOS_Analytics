from datetime import date

import pytest

from services.value_parsers import DateParser, LongTextParser, MoneyParser, NumberParser, TextParser


@pytest.mark.parametrize("raw,expected", [
    ("2026-01-26T00:00:00.000Z", date(2026, 1, 26)),   # GHL DATE: no timezone shift
    ("03/19/2026", date(2026, 3, 19)),
    ("03/19/26", date(2026, 3, 19)),
    ("1/8/26", date(2026, 1, 8)),
    ("12-04-2025", date(2025, 12, 4)),
    ("2026/02/04", date(2026, 2, 4)),
    ("03.19.26", date(2026, 3, 19)),
    (" 11/24/26 ", date(2026, 11, 24)),
    ("12-17-25", date(2025, 12, 17)),
    ("25/06/2026", date(2026, 6, 25)),     # day > 12 can only be day-first
])
def test_dates(raw, expected):
    assert DateParser(today=date(2026, 11, 30)).parse(raw).value == expected


@pytest.mark.parametrize("raw", ["0026-04-13T00:00:00.000Z", "0007-11-25T00:00:00.000Z", "1111-12-31T00:00:00.000Z",
                                 "2031-01-01", "soon", "13/45/2026", "09/18", "May 22", "11//24/26"])
def test_bad_dates_are_flagged_not_guessed(raw):
    parsed = DateParser(today=date(2026, 11, 30)).parse(raw)
    assert parsed.value is None and parsed.issue == "invalid"


def test_blank_date_is_not_an_issue():
    assert DateParser().parse(None).issue is None
    assert DateParser().parse("").issue is None


def test_visits_cap():
    parser = NumberParser(max_plausible=500)
    assert parser.parse(12).value == 12
    assert parser.parse(8779557778).issue == "implausible"


def test_money():
    assert MoneyParser().parse("$25,000").value == 25000
    assert MoneyParser().parse(10000.5).value == 10000.5
    assert MoneyParser().parse("n/a").issue == "invalid"


def test_text_cleanup():
    assert TextParser().parse("  Luis   Franco ").value == "Luis Franco"
    assert TextParser().parse(3674.0).value == "3674"
    assert TextParser().parse(["Uber Positive", "Lyft Negative"]).value == "Uber Positive, Lyft Negative"
    assert LongTextParser().parse("line 1  \n\n  line   2").value == "line 1\nline 2"
