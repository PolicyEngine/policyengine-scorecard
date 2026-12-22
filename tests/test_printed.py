"""scorecard_db/printed.py: a figure is read only where the print is plain.

Every rule is tested from both sides: the honest reading passes, and the
flipped, cut or mis-scaled one does not. Quotes marked # real are from
publications in this repository's harvests or a comparables search."""

import json
import math
from itertools import product
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from scorecard_db import printed
from scorecard_db.printed import Figure, Unreadable

FIXTURES = Path(__file__).parent / "fixtures"
MINUSES = "-−﹣－‐‑‒–⁻₋➖˗⁃\u00ad"
LONG_DASHES = "—―﹘⸺⸻"


def read(quote, raw, other=None):
    """Every reading of ``raw`` in the quote: (value, scale), or None where the
    print is not plain."""
    return [
        (f.value, f.scale) if isinstance(f, Figure) else None
        for f in printed.quoted(quote, raw, other)
    ]


PLAIN = [
    # quote, value_raw, value, scale
    ("costs £800m a year", "£800m", 800, "m"),
    ("Cost -800m and more", "-800m", -800, "m"),
    ("saves −US$434m a year", "−US$434m", -434, "m"),
    ("costs £-3.4bn", "£-3.4bn", -3.4, "bn"),
    ("a negative £434m effect", "negative £434m", -434, "m"),
    ("Cost minus 800m", "minus 800m", -800, "m"),
    ("a loss of minus about £434m", "minus about £434m", -434, "m"),
    ("&minus;£434m in 2027", "&minus;£434m", -434, "m"),
    ("up +0.8ppts", "+0.8ppts", 0.8, "pp"),
    ("a rise of 3.1ppts", "3.1ppts", 3.1, "pp"),  # real
    ("GBP 15bln by 2030", "GBP 15bln", 15, "bn"),
    ("revenue of $64B over ten years", "$64B", 64, "bn"),
    ("loses -$1.2T", "-$1.2T", -1.2, "tn"),
    ("post-tax £0.8bn", "post-tax £0.8bn", 0.8, "bn"),
    ("about £434 billion¹ a year", "£434 billion", 434, "bn"),
    ("costs £12 million.86 Next", "£12 million", 12, "m"),  # real
    ("from 35% in 2015 to 27% in 2020", "27%", 27, "pct"),  # real
    ("from 1,100 in 2022 to 11,980 by 2030", "11,980", 11980, None),  # real
    ("2028 -0.80 -0.61", "-0.80", -0.8, None),
    ("2028 9,710 3,850 -820m +100m", "-820m", -820, "m"),  # real
    ("2028 9,710 3,850 -820m +100m", "3,850", 3850, None),  # real
    ("Abolish Cliff 0.070 0.077 0.091", "0.077", 0.077, None),
    ("c.5% of households", "5%", 5, "pct"),
    ("10 per cent – and 25 per cent", "25 per cent", 25, "pct"),
    ("the 30-hour offer", "30", 30, None),
    ("2.1 per cent", "2.1 per cent", 2.1, "pct"),
    ("1200 to 1500 households", "1500", 1500, None),
    ("lifts 13,360 homes", "13,360", 13360, None),
]


@pytest.mark.parametrize("quote, raw, value, scale", PLAIN)
def test_plain_print_is_read(quote, raw, value, scale):
    assert read(quote, raw) == [(value, scale)]
    figure = printed.parse(raw)
    assert (figure.value, figure.scale) == (value, scale)


@pytest.mark.parametrize(
    "quote, raw",
    [
        # the sign is cut off
        ("saves −US$434m a year", "US$434m"),
        ("Cost -800m", "800m"),
        ("costs £-3.4bn", "3.4bn"),
        ("Cost minus 800m", "800m"),
        ("a negative £434m effect", "£434m"),
        ("minus about £434m", "£434m"),
        ("&minus;£434m", "£434m"),
        ("2028 -0.80 -0.61", "0.80"),
        # the scale is cut off
        ("Cost 800m", "800"),
        ("revenue of $64B over ten years", "$64"),
        ("up 3.1ppts", "3.1"),
        ("about £434 billion", "£434"),
        ("£434-billion", "£434"),
    ],
)
def test_a_cut_sign_or_scale_is_never_the_printed_figure(quote, raw):
    cut = printed.parse(raw)
    found = read(quote, raw)
    assert found and None not in found
    assert (cut.value, cut.scale) not in found


@pytest.mark.parametrize(
    "quote, raw",
    [
        ("Cost 10.07", "0.07"),
        ("Cost 800.4", "800"),
        ("Cost 800,400", "800"),
        ("Cost 800,400", "400"),
        ("raise £1¾bn", "£1"),
        ("raise £1½ billion", "£1"),
        ("raise £1 3/4 billion", "£1"),
        ("no number here", "£1"),
    ],
)
def test_part_of_a_number_is_not_in_the_quote(quote, raw):
    assert read(quote, raw) == []


# quote, value_raw, and a stated reading that keeps the number
UNCLEAR = [
    ("Net cost (£434m) a year", "(£434m)", "-£434m"),
    ("Net cost (US$434m) a year", "(US$434m)", "-US$434m"),
    ("Cost £(0.4)bn", "£(0.4)bn", "-£0.4bn"),
    ("one in ten (11%) impacted", "(11%)", "11%"),  # real
    ("static revenues (46%)", "46%", "46%"),
    ("raise £1¾bn", "£1¾bn", "£1.75bn"),
    ("raise £1½ billion", "£1½ billion", "£1.5 billion"),
    ("raise £1 3/4 billion", "£1 3/4 billion", "£1.75 billion"),
    ("spending – £6 billion.", "£6 billion", "£6 billion"),  # real
    ("+ £4.5 billion - £2.1 billion", "- £2.1 billion", "-£2.1 billion"),  # real
    ("2026 − £800m", "− £800m", "-£800m"),
    ("Tax cut --- 434", "434", "434"),
    ("Fuel duty 120 – 434 500", "434", "434"),
    ("costs £3—£4", "£3", "£3"),
    ("c£0.5bn per year", "£0.5bn", "£0.5bn"),  # real
    ("costs £20pw", "£20pw", "£20"),
    ("raises $64 B", "$64 B", "$64bn"),
    ("about £434 billion1 a year", "£434 billion", "£434 billion"),
    ("in itself lifting 10 000 children", "10 000 children", "10,000"),  # real
    ("raises £1–3bn", "£1", "£1bn"),
    ("from 29 to 25 per cent", "29", "29 per cent"),  # real
    ("lost 434-", "434-", "-434"),
    ("count: 1938", "1938", "1938"),  # real
    ("In 2027, 28 schools", "28", "28"),
    ("HK$434m", "$434m", "$434m"),
]


@pytest.mark.parametrize("quote, raw, reading", UNCLEAR)
def test_an_unclear_print_is_not_read_but_can_be_stated(quote, raw, reading):
    assert read(quote, raw) == [None]
    assert printed.same_number(raw, reading)


@pytest.mark.parametrize(
    "raw, reading",
    [
        ("(£434m)", "-£443m"),
        ("£10bn*", "£1bn"),
        ("(£1.5bn)", "£15bn"),
        ("£1¾bn", "£1bn"),
        ("£7-8bn a year", "£7bn"),
        ("80,0000", "80,000"),
        ("no number", "3"),
    ],
)
def test_a_reading_cannot_change_the_number(raw, reading):
    assert not printed.same_number(raw, reading)


@pytest.mark.parametrize(
    "raw",
    ["£1.2bn to £1.5bn", "", None, 3, "(£0.4bn)", "£1¾bn", "£434x", "£1bn billion"],
)
def test_value_raw_that_is_not_one_plain_number(raw):
    with pytest.raises(Unreadable):
        printed.parse(raw)


# --- ranges ---------------------------------------------------------------------

RANGES = [
    # quote, low as staged, high as staged, their values, the scale
    ("a net cost of ~£3-3.4bn compared", "£3", "3.4bn", 3, 3.4, "bn"),  # real
    ("raises £1–3bn", "£1", "3bn", 1, 3, "bn"),
    ("around £20 to £30 billion", "£20", "£30 billion", 20, 30, "bn"),  # real
    ("between £3bn – £3.4bn", "£3bn", "£3.4bn", 3, 3.4, "bn"),
    ("from −£4bn – −£3.4bn", "−£4bn", "−£3.4bn", -4, -3.4, "bn"),
    ("0.5% — 1.5%", "0.5%", "1.5%", 0.5, 1.5, "pct"),
    ("about $1500-2000 each", "$1500", "2000", 1500, 2000, None),
]


@pytest.mark.parametrize("quote, low, high, v1, v2, scale", RANGES)
def test_a_printed_range_reads_both_bounds(quote, low, high, v1, v2, scale):
    assert printed.prints_range(quote, low, high)
    assert read(quote, low, high) == [(v1, scale)]
    assert read(quote, high, low) == [(v2, scale)]
    # the separator is never the second bound's sign
    dash = quote[quote.index(low) + len(low) :].strip()[0]
    if not dash.isalnum():
        value = printed.parse(high)
        for signed in (dash + high, f"{dash} {high}"):
            assert (-value.value, value.scale) not in read(quote, signed, low)


@pytest.mark.parametrize(
    "quote, low, high",
    [
        ("2028 58,510 3,850 -580m +630m +90m +140m", "-580m", "+140m"),
        ("-820m +150m", "-820m", "+150m"),
        ("£500m -£800m", "£500m", "£800m"),
        ("£500m; £800m", "£500m", "£800m"),
        ("£500m – £800m", "£600m", "£800m"),
        ("£1,500m - £800m", "500m", "£800m"),
    ],
)
def test_two_figures_side_by_side_are_not_a_range(quote, low, high):
    assert not printed.prints_range(quote, low, high)


def test_a_shared_scale_is_marked():
    first, second = (
        printed.quoted("raises £1–3bn", a, b)[0]
        for a, b in (("£1", "3bn"), ("3bn", "£1"))
    )
    assert first.shared_scale and first.currency == second.currency == "£"
    assert not second.shared_scale


def test_a_minus_before_a_range_is_unclear():
    assert read("a change of -2 to 5%", "5%", "-2") == [None]
    assert read("a change of -2 to 5%", "-2", "5%") == [None]


@pytest.mark.parametrize(
    "quote, low, high",
    [
        # two policies, two years or a change, not one range
        (
            "would cost around £100 million or £250 million",
            "£100 million",
            "£250 million",
        ),
        ("£0.2bn and £0.8bn respectively", "£0.2bn", "£0.8bn"),
        ("will rise from £0.4bn to £0.8bn by 2030-31", "£0.4bn", "£0.8bn"),
        ("falls to between £800m and £100m", "£100m", "£800m"),
        ("from -£300m to +£500m", "-£300m", "+£500m"),
    ],
)
def test_two_figures_are_not_a_range_by_being_joined(quote, low, high):
    assert not printed.prints_range(quote, low, high)


@pytest.mark.parametrize(
    "quote, low, high",
    [
        (
            "between £0.4 billion and around £0.5 billion",
            "£0.4 billion",
            "£0.5 billion",
        ),
        ("ranging from £0.4bn to £0.5bn", "£0.4bn", "£0.5bn"),
        ("£1bn up to £3bn", "£1bn", "£3bn"),
        ("between 1 and 2 percentage points", "1", "2 percentage points"),
        ("between £500m and £1.2bn", "£500m", "£1.2bn"),
    ],
)
def test_a_range_may_qualify_its_bounds(quote, low, high):
    assert printed.prints_range(quote, low, high)


@pytest.mark.parametrize(
    "quote, raw",
    [
        ("Net yield (£434m*)", "£434m"),
        ("Net yield (£434m [1])", "£434m"),
        ("minus nearly £434m", "£434m"),
        ("minus an estimated £434m", "£434m"),
        ("Net yield −c.£434m", "£434m"),
        ("Net yield (-) £434m", "£434m"),
        ("£800m minus £434m of behaviour", "£434m"),
        ("a net £434m CR", "£434m"),
        ("4.34 × 10^8", "4.34"),
        ("a rise of 50 basis points", "50"),
        ("45p for every pound", "45p"),
        ("a cost of £434 (thousands)", "£434"),
        ("a cost of £434 grand", "£434"),
        ("0,434 %", "0,434 %"),
        ("£1 1⁄2 billion", "£1 1⁄2 billion"),
    ],
)
def test_a_print_with_two_meanings_needs_a_reading(quote, raw):
    assert read(quote, raw) == [None]


@pytest.mark.parametrize(
    "quote, raw",
    [
        # half of a number is not the number
        ("£1 434m", "434m"),
        ("£1.434bn a year", ".434bn"),
        ("£1.434bn a year", "£1."),
        ("£1\u00a0434m", "434m"),
        ("£1'434m", "434m"),
        ("£1·8bn", "£1"),
        ("4.34E+08", "4.34"),
        ("In 2027-28 it", "28"),
    ],
)
def test_a_part_of_a_number_is_not_quoted(quote, raw):
    assert not [f for f in printed.quoted(quote, raw) if isinstance(f, printed.Figure)]


@pytest.mark.parametrize(
    "quote, raw, value, scale",
    [
        ("cell | 4.34E+08", "4.34E+08", 4.34e8, None),
        ('{"% change": 6.1e-05}', "6.1e-05", 6.1e-5, None),
        ("£1\u00a0434m", "£1\u00a0434m", 1434, "m"),
        ("£1'434m", "£1'434m", 1434, "m"),
        ("£1·8bn", "£1·8bn", 1.8, "bn"),
        ("grants for 5,000 K-12 students", "5,000", 5000, None),
        ("0.2 m/m", "0.2", 0.2, None),
        ("(−2.5 per cent)", "-2.5 per cent", -2.5, "pct"),
        ("a rise of 3 per cent points", "3 per cent points", 3, "pp"),
        ("a rise of 3%-points", "3%-points", 3, "pp"),
        ("a rise of 3 percentage pts", "3 percentage pts", 3, "pp"),
    ],
)
def test_other_plain_forms_read(quote, raw, value, scale):
    figures = [f for f in printed.quoted(quote, raw) if isinstance(f, printed.Figure)]
    assert [(f.value, f.scale) for f in figures] == [(pytest.approx(value), scale)]


@pytest.mark.parametrize(
    "quote, raw, currency",
    [
        ("434 million dollars", "434 million", "$"),
        ("434 million USD", "434 million", "USD"),
        ("434 million euros", "434 million", "€"),
        ("CHF 434m", "434m", "CHF"),
        ("Tackling benefit fraud 434", "434", None),
    ],
)
def test_the_currency_may_stand_on_either_side(quote, raw, currency):
    (figure,) = printed.quoted(quote, raw)
    assert figure.currency == currency


@pytest.mark.parametrize(
    "raw, reading, same",
    [
        ("half a million", "0.5 million", True),
        ("six million", "6 million", True),
        ("one in four", "25%", True),
        ("two-thirds", "66.7%", True),
        ("one percentage point", "1 percentage point", True),
        ("45p", "£0.45", True),
        ("50 basis points", "0.5 percentage points", True),
        ("half a million", "0.6 million", False),
        ("one in four", "40%", False),
        ("two-thirds", "33.3%", False),
        ("45p", "£45", False),
        ("45p", "45", False),
        ("1p", "1 percentage point", True),
        ("50 basis points", "50 percentage points", False),
        ("not stated", "5", False),
    ],
)
def test_a_reading_gives_the_number_the_words_give(raw, reading, same):
    assert printed.same_number(raw, reading) is same


@pytest.mark.parametrize(
    "quote, listed",
    [
        ("up to £434m", True),
        ("£434m+ a year", True),
        ("at least £434m", True),
        ("£434m a month", True),
        ("£434m over five years", True),
        ("£434m a year", True),
        ("costs £434m in 2027-28", False),
    ],
)
def test_qualifiers_beside_a_figure(quote, listed):
    assert bool(printed.qualifiers(quote, "£434m")) is listed


@pytest.mark.parametrize(
    "quote, word",
    [
        ("above £434m", "above"),
        ("below £434m", "below"),
        ("nearly £434m", "nearly"),
        ("almost £434m", "almost"),
        ("at most £434m", "at most"),
        ("more than £434m", "more than"),
        ("no more than £434m", "no more than"),
        ("less than £434m", "less than"),
        ("£434m+ in 2027-28", "+"),
        ("fewer than £434m", "fewer than"),
        ("not more than £434m", "not more than"),
        ("exceeds £434m", "exceeds"),
        ("£434m or more", "or more"),
        ("£434m or less", "or less"),
        ("£434m or fewer", "or fewer"),
        ("£434m or under", "or under"),
        ("£434m or over", "or over"),
        ("£434m OR MORE", "or more"),
        ("£434m Or More", "or more"),
        ("£434m quarterly", "quarterly"),
        ("£434m daily", "daily"),
        ("£434m weekly", "weekly"),
        ("£434m monthly", "monthly"),
        ("£434m each quarter", "each quarter"),
        ("£434m every day", "every day"),
        ("£434m pm", "pm"),
    ],
)
def test_each_bound_word_is_found(quote, word):
    assert printed.qualifiers(quote, "£434m") == [word]


@pytest.mark.parametrize("raw", ["one in 15", "three in 10", "1 in 15", "one in four"])
def test_a_proportion_is_never_a_plain_number(raw):
    (found,) = printed.quoted(f"affects {raw} children", raw)
    assert isinstance(found, printed.Unreadable)


@pytest.mark.parametrize("words", ["or overseas", "or undergraduates", "or lesser"])
def test_a_longer_word_is_not_a_bound(words):
    assert printed.qualifiers(f"£434m {words}", "£434m") == []


@pytest.mark.parametrize("word", ["minus", "negative"])
def test_a_word_for_a_minus_is_a_caution(word):
    marks = printed.cautions(f"{word} the effect of it £434m", "£434m", positive=True)
    assert any("sign" in m for m in marks)
    assert not printed.cautions("the effect of it £434m", "£434m", positive=True)


def test_a_loose_range_keeps_what_each_bound_prints():
    quote = "From £6 -9m"
    (low,) = printed.quoted(quote, "£6", "9m")
    (high,) = printed.quoted(quote, "9m", "£6")
    assert (low.scale, low.currency, low.sign) == ("m", "£", None)
    assert (high.scale, high.sign) == ("m", None)
    # the second bound's own sign counts, though the dash before it doesn't
    for own, sign in (("−9m", -1), ("+9m", 1)):
        (high,) = printed.quoted(f"From £6 -{own}", own, "£6")
        assert (high.scale, high.sign) == ("m", sign)
    # two cells, unless the claims are a range
    (alone,) = printed.quoted(quote, "£6")
    assert alone.scale is None
    (first,) = printed.quoted("From -£6m -$9bn", "-£6m", "$9bn")
    assert (first.sign, first.scale, first.currency) == (-1, "m", "£")
    (second,) = printed.quoted("From -£6m -$9bn", "$9bn", "-£6m")
    assert (second.sign, second.scale, second.currency) == (None, "bn", "$")


def test_context_marks_every_place():
    assert printed.context("2027: −£1m | 2028: £1m", "£1m").count("«£1m»") == 2
    assert printed.context("costs £1m", "£2m") == "costs £1m"


def test_a_signed_number_in_a_caption_is_evidence():
    assert [f.value for f in printed.same_size("Net effect: +434", 434)] == [434]
    assert [f.value for f in printed.same_size("Net effect: -434", 434)] == [-434]
    assert printed.same_size("Net effect: 434", 434) == []
    both = printed.same_size("Net effect: -434 (a cost of 434)", 434)
    assert [f.value for f in both] == [-434, 434]


@pytest.mark.parametrize("sign, value", [("+", 1), ("−", -1)])
@pytest.mark.parametrize("after", ["¹", "/year"])
def test_a_signed_caption_no_reader_can_parse_is_still_evidence(sign, value, after):
    (found,) = printed.same_size(f"Net effect: {sign}434{after}", 434)
    assert isinstance(found, printed.Unreadable) and found.sign == value
    assert printed.same_size(f"Net effect: 434{after}", 434) == []


def test_a_dash_that_may_join_a_range_gives_no_sign():
    quote = "marginal rates of 6.9 -9.6pp"
    (found,) = printed.quoted(quote, "9.6pp", "6.9")
    assert isinstance(found, printed.Unreadable) and found.sign is None
    (alone,) = printed.quoted(quote, "9.6pp")
    assert alone.value == -9.6


@pytest.mark.parametrize(
    "quote, raw",
    [
        ("from 31% in 2024/25 to 29.5% by 2029/30", "29.5%"),
        ("fell in 2024 to 29.5%", "29.5%"),
        ("£13 billion in 2030-31", "£13 billion in 2030-31"),
        ("from 5%-−2000 or so", "5%"),
        ("from 1,100 in 2022 to 11,980", "11,980"),
        ("from £1.1bn in 2024/25 to £3.4bn", "£3.4bn"),
        ("costs £850 million in 2026-27", "£850 million"),
        ("stays at 5% to 2030", "5%"),
    ],
)
def test_a_year_is_not_the_other_end_of_a_range(quote, raw):
    assert not list(printed.neighbours(quote, raw))


@pytest.mark.parametrize(
    "quote, raw",
    [
        ("1500 to 2000 children", "2000"),
        ("1500 to 2000 children", "1500"),
        ("£1500 to 2000 a year", "£1500"),
        ("£2000 to £2500 a year", "£2500"),
        ("2000 to 2500 children", "2500"),
        ("£1bn to £2030m", "£1bn"),
        ("between £1.5 thousand and £2000 a year", "£2000"),
        ("£1k to £2000 a year", "£2000"),
        ("£1k to 2000 a year", "2000"),
        ("by 2000 to 2500 a year", "2500"),
        ("in 2000 to 2500 households", "2500"),
    ],
)
def test_a_figure_the_size_of_a_year_still_joins_a_range(quote, raw):
    assert list(printed.neighbours(quote, raw))


@pytest.mark.parametrize(
    "quote,raw,words",
    [
        ("would save the average household over £110 a year", "over £110", "over"),
        (
            "would cost the Treasury just over £3 billion",
            "just over £3 billion",
            "just over",
        ),
        ("would cost £3 billion or more", "£3 billion or more", "or more"),
        ("would cost £3 billion or more", "£3 billion", "or more"),
        ("would cost around £3 billion", "around £3 billion", None),
    ],
)
def test_the_staged_text_may_take_in_the_bound(quote, raw, words):
    found = [w for w in printed.qualifiers(quote, raw) if w not in printed.YEARLY]
    assert found == ([words] if words else [])


@pytest.mark.parametrize(
    "quote, raw, value, scale",
    [
        # signs
        ("֊0.4%", "0.4%", -0.4, "pct"),
        ("a|-0.4%|b", "-0.4%", -0.4, "pct"),
        ('"-0.4%"', "-0.4%", -0.4, "pct"),
        ("“-0.4%”", "-0.4%", -0.4, "pct"),
        ("~-0.4%", "-0.4%", -0.4, "pct"),
        ("−\ufe0f0.4%", "-0.4%", -0.4, "pct"),
        ("+0.4%", "0.4%", 0.4, "pct"),
        ("minus around 0.4%", "0.4%", -0.4, "pct"),
        ("terminus 0.4%", "0.4%", 0.4, "pct"),
        ("2027 -£28", "-£28", -28, None),
        # scales
        ("£5trn", "£5trn", 5, "tn"),
        ("£5mn", "£5mn", 5, "m"),
        ("£5mln", "£5mln", 5, "m"),
        ("£5k", "£5k", 5, "k"),
        ("£5 thousand", "£5 thousand", 5, "k"),
        # what may touch a number
        ("£4\u200b34m", "£434m", 434, "m"),
        ("0.4%² of", "0.4%", 0.4, "pct"),
        ("(46% of all)", "46%", 46, "pct"),
        ("c.5%", "5%", 5, "pct"),
        (")5%", "5%", 5, "pct"),
        ("No.10", "10", 10, None),
        # the scale after a closing bracket, or before a range's dash
        ("(about £434) million", "£434", 434, "m"),
        ("£3bn-£5bn", "£3bn", 3, "bn"),
        ("x=5%", "5%", 5, "pct"),
        ("5-year", "5", 5, None),
        # a number that could be a year is one only when it is bare
        ("£2028", "£2028", 2028, None),
        ("2028m", "2028m", 2028, "m"),
        ("-2028", "-2028", -2028, None),
    ],
)
def test_small_marks_read(quote, raw, value, scale):
    assert read(quote, raw) == [(value, scale)]


@pytest.mark.parametrize(
    "quote, raw",
    [
        ("x ︱0.4%", "0.4%"),
        ("£5t", "£5t"),
        ("$64Basic", "$64"),
        ("5 crore", "5"),
        ("5 lakh", "5"),
        ("5 dozen", "5"),
        ("£5mil", "£5"),
        ("£5 mio", "£5"),
        ("£5bil", "£5"),
        ("5 hundred", "5"),
        ("£5* million", "£5"),
        ("minus0.4%", "0.4%"),
        ("2027 -28", "-28"),
        ("a+0.4%", "0.4%"),
        ("(£5) million", "£5"),
        ("(£5 million)", "£5 million"),
        ("(£434m²)", "£434m"),  # a footnote mark inside the bracket
        ("0.4%-", "0.4%"),
        ("5/6", "5"),
        ("5/6", "6"),
        ("FY 28", "28"),
        ("2027 to 28", "28"),
        ("2027 through 28", "28"),
        ("in 2028", "2028"),
        ("1,2", "1,2"),
        ("a5", "5"),
    ],
)
def test_small_marks_that_need_a_reading(quote, raw):
    assert read(quote, raw) == [None]


@pytest.mark.parametrize(
    "quote, one, other",
    [
        ("£1bn to 3", "£1bn", "3"),  # a scale on the first bound only
        ("2027 to 2028", "2027", "2028"),  # two years
        ("£500m -£800m", "£500m", "£800m"),  # two cells, or a range
        ("£500m- £800m", "£500m", "£800m"),
    ],
)
def test_bounds_that_need_a_reading(quote, one, other):
    assert read(quote, one, other) == read(quote, other, one) == [None]


def test_a_plus_ends_a_minus_before_a_range():
    assert read("-£1bn to +£2bn", "-£1bn", "+£2bn") == [(-1, "bn")]
    assert read("-£1bn to £2bn", "-£1bn", "£2bn") == [None]


def test_a_fraction_after_a_figure_is_not_dropped():
    with pytest.raises(printed.Unreadable, match="a fraction follows it"):
        printed.parse("£5¾bn")


def test_a_range_is_between_whole_numbers():
    assert not printed.prints_range("£1–3.5bn", "£1", "3bn")
    assert not printed.prints_range("11 to 3%", "1", "3%")
    assert not printed.prints_range("£1 to £30", "£1", "£3")
    first, second = (
        printed.quoted("1bn to £3bn", a, b)[0]
        for a, b in (("1bn", "£3bn"), ("£3bn", "1bn"))
    )
    assert first.currency == second.currency == "£"


@pytest.mark.parametrize(
    "raw, reading, same",
    [
        ("£1¾bn", "£1.75bn", True),
        ("£1¾bn", "£1.7bn", False),
        ("1,2", "1.2", True),
        ("1,2", "12", True),
        ("1,2", "13", False),
    ],
)
def test_a_reading_of_odd_separators_and_fractions(raw, reading, same):
    assert printed.same_number(raw, reading) is same


def test_an_unclear_print_still_says_its_scale_and_currency():
    (alone,) = printed.quoted("a cost of (£434m)", "£434")
    (bound,) = printed.quoted("a change of -£2m to £5m", "£5", "-£2m")
    for unclear in (alone, bound):
        assert isinstance(unclear, printed.Unreadable)
        assert (unclear.scale, unclear.currency) == ("m", "£")


def test_the_currency_nearest_the_number_is_its_own():
    (figure,) = printed.quoted("$ -£434m", "-£434m")
    assert figure.currency == "£"


def test_a_period_label_is_not_two_numbers():
    assert printed.count("In 2027-28 it cost 28", "28") == 1
    assert printed.count("2027/28", "28") == 0
    assert printed.count("cost £434\u00a0m", "£434 m") == 1


def test_labels():
    assert printed.labels("Exchequer impact (£ million) | 1,045") == {("£", "m")}
    assert printed.labels("£ thousand | £bn") == {("£", "k"), ("£", "bn")}
    assert printed.labels("($m): 434; £'000") == {("$", "m"), ("£", "k")}
    assert printed.labels("It costs £434 million") == set()


# --- properties -------------------------------------------------------------------

UNITS = {"m": "m", "bn": "bn", " billion": "bn", "%": "pct", "": None}


@given(
    cents=st.integers(0, 10**9),
    currency=st.sampled_from(["", "£", "US$", "GBP "]),
    unit=st.sampled_from(sorted(UNITS)),
    minus=st.sampled_from(["", *MINUSES, "minus ", "negative "]),
    grouped=st.booleans(),
)
def test_printed_values_read_back(cents, currency, unit, minus, grouped):
    size = cents / 100
    raw = f"{minus}{currency}{size:{',' if grouped else ''}.2f}{unit}"
    value = -size if minus and size else size
    figure = printed.parse(raw)
    assert math.isclose(figure.value, value)
    assert figure.scale == UNITS[unit]
    quotes = [f"a figure of {raw} in total", f"{raw}."]
    if minus not in ("minus ", "negative "):  # after a number, "minus" subtracts
        quotes.append(f"1.5 {raw} 2.5")
    for quote in quotes:
        found = read(quote, raw)
        assert found == [(figure.value, figure.scale)], quote


def _labels():
    labels = json.loads((FIXTURES / "comparables_range_labels.json").read_text())
    assert len(labels) == len(set(labels)) == 165
    return labels


def test_no_label_or_dash_changes_a_sign():
    """Over every label, joining mark, dash and spacing: the unsigned number is
    never read as the figure where a dash stands before it, the signed number
    is never read as positive, and a range separator is never a sign."""
    wrong, cells = [], 0
    joins = ("{} ", "{}: ", "{} | ", "{}, ", "({}) ")
    raw, size, scale, other = "£0.8bn", 0.8, "bn", "£0.5bn"
    for label, join in product(_labels(), joins):
        prefix = join.format(label)
        cases = [(prefix + raw, raw, None, {(size, scale)})]
        for bound in (None, other):
            cases.append((f"{prefix}({raw})", raw, bound, {None}))
            for glyph in MINUSES + LONG_DASHES:
                tight, spaced = f"{glyph}{raw}", f"{glyph} {raw}"
                minus = {(-size, scale)} if glyph in MINUSES else {None}
                cases += [
                    (prefix + tight, raw, bound, minus),
                    (prefix + tight, tight, bound, minus),
                    (prefix + spaced, raw, bound, {None}),
                    (prefix + spaced, spaced, bound, {None}),
                ]
                as_range = {(size, scale)} if bound else {None}
                cases += [
                    (f"{prefix}{other}{tight}", raw, bound, as_range),
                    (f"{prefix}{other} {spaced}", raw, bound, as_range),
                    (f"{prefix}{other}{tight}", tight, bound, {None}),
                    (f"{prefix}{other} {spaced}", spaced, bound, {None}),
                ]
        for quote, value_raw, bound, expected in cases:
            cells += 1
            if set(read(quote, value_raw, bound)) != expected:
                wrong.append((quote, value_raw, bound, expected))
    assert cells > 250_000
    assert not wrong, f"{len(wrong)} wrong cells, including {wrong[:3]}"


@pytest.mark.parametrize(
    "raw,reading", [("nothing", "0"), ("no households", "0"), ("124, 000", "124000")]
)
def test_zero_and_grouped_readings(raw, reading):
    assert printed.same_number(raw, reading)
    assert not printed.same_number(raw, "124")


@pytest.mark.parametrize(
    "label,scale",
    [("£bln", "bn"), ("USD mln", "m"), ("£trn", "tn"), ("£B", "bn"), ("£T", "tn")],
)
def test_heading_abbreviations(label, scale):
    assert printed.labels(label) == {(label.split()[0] if " " in label else "£", scale)}


def test_a_date_is_not_a_linked_figure_and_a_count_like_a_year_is():
    assert not list(printed.neighbours("£850 million in 2026-27", "£850 million"))
    assert list(printed.neighbours("1500 to 2000 children", "1500"))


def test_change_to_a_cash_level():
    assert not printed.prints_range("increases by 35% to £301", "35%", "£301")
    assert printed.prints_range("35% to 40%", "35%", "40%")


def test_a_table_row_of_three_digit_cells_needs_a_reading():
    quote = "Total estimated properties in scope 165 166 167"
    assert read(quote, "166") == [None]
    assert printed.same_number("166", "166")
    assert not printed.quoted("Cost £12 345 678", "£12")
    assert not printed.quoted("Cost £12 345 678", "345")
    assert not printed.quoted("Cost £12 345 678", "678")
    assert not printed.quoted("Cost £12 345.67", "£12")


def test_sheet_cues_for_bare_numbers():
    for quote in (
        "Amounts in millions | 575",
        "Tax in USD | 575",
        "Only £1 is cash. Hours 575",
    ):
        assert any("scale" in m for m in printed.cautions(quote, "575", positive=True))
    assert not printed.cautions("Decile 5 £15 20%", "20%", positive=True)
    assert not printed.cautions("£1 – £3bn", "£3bn", positive=True, ranged=True)
    assert not printed.qualifiers("up to 1. Cost 575 | 3 weekly", "575")


def test_a_year_is_not_a_group_of_digits_or_a_denominator():
    assert not printed.same_number("In May 2025, 124,000 families", "2025124000")
    assert not printed.same_number("£554 in 2025-26", str(554 / 2025))
    assert printed.same_number("124, 000 families", "124000")
