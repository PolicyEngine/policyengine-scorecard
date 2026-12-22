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
    ("from -£300m to +£500m", "-£300m", "+£500m", -300, 500, "m"),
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
    for quote in (f"a figure of {raw} in total", f"{raw}.", f"1.5 {raw} 2.5"):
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
