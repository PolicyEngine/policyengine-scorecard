"""Read a figure the way a source prints it.

Around a number, prose and tables use the same marks for different things. A
dash is a minus, a range or punctuation. Brackets are an accounting negative or
an aside. A letter is a scale or a footnote. This module reads the plain forms,
where each mark has one meaning, and raises ``Unreadable`` for everything else.
It never guesses: the author of a claim then states how the figure reads
(``reading`` in docs/COMPARABLES.md), and a reviewer checks that against the
source.

Two properties hold, and tests/test_printed.py checks them:

- a figure this module reads has the sign, size and scale the source printed;
- a figure it cannot read can still be staged, with a stated reading.
"""

from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass


class Unreadable(ValueError):
    """The printed form has more than one meaning, or none this module knows."""


@dataclass(frozen=True)
class Figure:
    """A printed number: signed, before its scale is applied."""

    value: float
    scale: str | None = None  # k, m, bn, tn, pct, pp, or None when none is printed
    currency: str | None = None  # as printed: "£", "US$", "GBP"
    # the scale is printed once for a range, after the other bound
    shared_scale: bool = False


# What each printed currency can be. A bare "$" is any dollar the scorecard holds.
CURRENCIES = {
    "£": ("gbp",),
    "GB£": ("gbp",),
    "GBP": ("gbp",),
    "$": ("usd", "nzd"),
    "US$": ("usd",),
    "USD": ("usd",),
    "NZ$": ("nzd",),
    "NZD": ("nzd",),
    "€": ("eur",),
    "EUR": ("eur",),
    "C$": (),
    "CA$": (),
    "CAD": (),
    "A$": (),
    "AU$": (),
    "AUD": (),
    "¥": (),
    "₹": (),
}

# A minus glyph counts only when it touches the number (or its currency) and
# nothing but a space or an opening mark stands before it. A soft hyphen is what
# some PDF text layers give for a minus.
_MINUS = "-−﹣－‐‑‒–⁻₋➖˗⁃֊\u00ad"
# An em dash is punctuation or a range, never plainly a minus.
_LONG_DASH = "—―﹘⸺⸻︱︲"
_DASH = _MINUS + _LONG_DASH
_OPENERS = "([{,;:|\"'“‘"
_CURRENCY = re.compile(
    "(?:" + "|".join(sorted(map(re.escape, CURRENCIES), key=len, reverse=True)) + ")$",
    re.IGNORECASE,
)
_FRACTIONS = "¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞"

_TOKEN = re.compile(r"(?<!\d)(?<!\d[.,])(?:\d+(?:[.,]\d+)*|(?<![\w.])\.\d+)")
_PLAIN_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+")

# "$64B" and "$1.2T" are billions and trillions only as an uppercase letter
# touching the number.
_SCALE = re.compile(
    r"(?:(?P<B>(?-i:B))|(?P<T>(?-i:T)))(?![a-z0-9])"
    r"|(?:\s*|-)(?:"
    r"(?P<bn>bn|bln|billion)|(?P<tn>tn|trn|trillion)|(?P<m>m|mn|mln|million)"
    r"|(?P<k>k|thousand)|(?P<pp>ppts?|pp|p\.p\.|percentage[ -]points?)"
    r"|(?P<pct>per ?cent)"
    r")(?![a-z0-9])"
    r"|\s*(?:(?P<pp2>% ?(?:points?|pts?)(?![a-z0-9]))|(?P<pct2>%))",
    re.IGNORECASE,
)
_SCALE_NAMES = {"B": "bn", "T": "tn", "pp2": "pp", "pct2": "pct"}
# Words after a number that change its size and that no normalization covers.
_SCALE_WORDS = (
    "hundred|thousands?|millions?|billions?|trillions?|bn|bln|tn|trn|mn|mln|mm|"
    "bil|mil|mio|mrd|crore|lakh|dozen|b|t|m|k|ppts?|pp|per ?cent"
)
_OTHER_SCALE = re.compile(rf"[\s*†‡§]*-?(?:{_SCALE_WORDS})(?![a-z0-9])", re.IGNORECASE)
_AFTER = " ,.;:!?)]}\"'’”|…*†‡§"
_RANGE_WORD = r"\s+(?:to|and|or)\s+"


def normalise(text) -> str:
    """One spelling for what carries no meaning: entities, zero-width characters,
    variation selectors, runs of space, thin-space thousands, and a superscript
    footnote after a word."""
    s = html.unescape(str(text))
    s = re.sub(r"(?<=\d)[\u2009\u202f](?=\d{3}(?!\d))", ",", s)
    s = "".join(
        c
        for c in s
        if c == "\u00ad" or not (unicodedata.category(c) == "Cf" or c == "\ufe0f")
    )
    s = re.sub(r"(?<=[A-Za-z%)])[⁰¹²³⁴⁵⁶⁷⁸⁹]+", "", s)
    return " ".join(s.split())


def _number(token: str) -> float:
    if not _PLAIN_NUMBER.fullmatch(token):
        raise Unreadable(f"{token!r} is not one plainly printed number")
    return float(token.replace(",", ""))


def _before(text: str, start: int, end: int) -> tuple[int, str | None]:
    """The sign and currency printed before the number at ``text[start:end]``."""
    left = text[:start]
    currency = None

    def take_currency(s: str) -> str:
        nonlocal currency
        found = _CURRENCY.search(s)
        if found and currency is None:
            currency = found.group().upper()
            return s[: found.start()]
        return s

    body = left.rstrip()
    rest = take_currency(body)
    if rest is body:
        rest = left  # no currency: a space belongs to what stands before
    rest = rest.rstrip("~≈")
    touching = rest.rstrip()
    spaced = touching != rest
    mark = touching[-1:]
    word = re.search(
        r"(?<![\w-])(?:minus|negative)(?: (?:about|around|roughly|approximately|some))?$",
        touching,
        re.IGNORECASE,
    )
    if word and spaced:
        return -1, currency
    if mark and mark in _LONG_DASH:
        raise Unreadable("an em dash before it may be punctuation, a range or a minus")
    if mark and mark in _MINUS:
        if spaced:
            raise Unreadable(
                "a spaced dash before it may be punctuation, a range or a minus"
            )
        outside = touching[:-1]
        if currency is None:
            outside = take_currency(outside)  # "£-0.4bn"
        if outside and not (outside[-1].isspace() or outside[-1] in _OPENERS + "~≈"):
            raise Unreadable("the dash before it is joined to other text")
        year = re.search(r"(?<!\d)(\d{4})\s+$", outside)
        if currency is None and year and _next_year(year[1], text[start:end]):
            raise Unreadable("it reads as part of a period")
        return -1, currency
    if mark == "+" and not spaced:
        touching = touching[:-1]
        mark = touching[-1:]
        if not mark or mark.isspace() or mark in _OPENERS:
            return 1, currency
    if mark == "(" and _bracket_closes(text, end):
        raise Unreadable("brackets around it may be an accounting negative or an aside")
    if spaced or not mark or mark in _OPENERS:
        return 1, currency
    if mark == "." and currency is None and re.search(r"[A-Za-z]\.$", touching):
        return 1, currency  # "c.5%", "No.10"
    if mark in ".)]}”’!?=":
        return 1, currency
    raise Unreadable(f"it is joined to {mark!r}")


def _bracket_closes(text: str, end: int) -> bool:
    after = text[end:]
    scale = _SCALE.match(after)
    if scale:
        after = after[scale.end() :]
    return after.lstrip().startswith(")")


def _next_year(year: str, tail: str) -> bool:
    return len(tail) == 2 and tail.isdigit() and (int(year) + 1) % 100 == int(tail)


def _after(text: str, end: int) -> str | None:
    """The scale printed after the number that ends at ``end``."""
    after = text[end:]
    if after[:1] == ")":
        # "£(0.4)bn": only reached for a bracket that _before did not refuse
        after = after[1:]
    found = _SCALE.match(after)
    if found:
        name = found.lastgroup or ""
        tail = after[found.end() :]
        if _OTHER_SCALE.match(tail):
            raise Unreadable("two scale words follow it")
        if re.match(rf"[{_DASH}](?![^\W_]|[£$€])", tail):
            raise Unreadable("a dash after it may be a trailing minus")
        return _SCALE_NAMES.get(name, name)
    if re.match(rf"\s*-?(?:{_SCALE_WORDS})\d", after, re.IGNORECASE):
        raise Unreadable("a digit is joined to its scale, perhaps a footnote")
    other = _OTHER_SCALE.match(after)
    if other:
        raise Unreadable(f"unsupported scale {other.group().strip(' *†‡§-')!r}")
    if re.match(rf"\s*(?:\d+/\d+|[{_FRACTIONS}])", after):
        raise Unreadable("a fraction follows it")
    # "£1 to £3 billion": the scale is printed once, after the second number
    partner = re.match(
        rf"(?:[{_DASH}]|\s+[{_DASH}]\s+|{_RANGE_WORD})[^\s\d]{{0,4}}\s?({_TOKEN.pattern})",
        after,
    )
    if partner and _SCALE.match(after[partner.end() :]):
        raise Unreadable("the scale is printed once, after the next number")
    head = after[:1]
    if not head or head in _AFTER:
        return None
    if head in _DASH:
        if re.match(rf"[{_DASH}][A-Za-z]", after):
            return None  # "the 30-hour offer"
        raise Unreadable("a dash joins it to what follows")
    joined = re.match(r"[^\W\d_]+", after)
    if joined:
        raise Unreadable(f"unsupported scale {joined.group()!r}")
    raise Unreadable(f"it is joined to {head!r}")


def _refuse_period(text: str, start: int, end: int, figure: Figure) -> None:
    """A year or the tail of a period label is not a published value."""
    token = text[start:end]
    if figure.currency or figure.scale or figure.value < 0 or not token.isdigit():
        return
    left = text[:start]
    label = re.search(r"(\d{4})\s*(?:[^\w\s]|to|through|thru)\s*$", left)
    if (
        (len(token) == 4 and 1900 <= int(token) <= 2100)
        or (label and _next_year(label[1], token))
        or re.search(r"\b(?:FYE?|CY|TY|AY|years?)\s*['’]?$", left, re.IGNORECASE)
    ):
        raise Unreadable("it reads as a year or part of a period")


def _read(text: str, start: int, end: int, *, quoted: bool) -> Figure:
    size = _number(text[start:end])
    sign, currency = _before(text, start, end)
    figure = Figure(sign * size if size else 0.0, _after(text, end), currency)
    if quoted:
        _refuse_period(text, start, end, figure)
    return figure


def parse(value_raw) -> Figure:
    """The figure a ``value_raw`` prints. One number per claim: a range is two."""
    if not isinstance(value_raw, str) or not value_raw.strip():
        raise Unreadable(f"value_raw must be a nonempty string: {value_raw!r}")
    text = normalise(value_raw)
    numbers = list(_TOKEN.finditer(text))
    if len(numbers) != 1:
        raise Unreadable(
            f"value_raw {value_raw!r} carries {len(numbers)} numbers; stage one "
            "number per claim (a range is two claims)"
        )
    return _read(text, *numbers[0].span(), quoted=False)


def _spans(quote: str, raw: str) -> list[tuple[int, int]]:
    """Where a normalised quote prints ``raw`` without cutting a number."""
    out = []
    lead = r"(?<!\d)(?<!\d[.,])" if raw[:1].isdigit() else ""
    tail = (
        rf"(?!\d)(?![.,]\d)(?!\s?[{_FRACTIONS}])(?!\s\d+/\d)"
        if raw[-1:].isdigit()
        else ""
    )
    for m in re.finditer(f"{lead}{re.escape(raw)}{tail}", quote):
        out.append(m.span())
    return out


def count(quote, value_raw) -> int:
    """How many times the quote prints ``value_raw``, whatever its sign."""
    return len(_spans(normalise(quote), normalise(value_raw)))


def quoted(quote, value_raw, other_bound=None) -> list[Figure | Unreadable]:
    """Each place the quote prints ``value_raw``, read in its context. With
    ``other_bound``, a place where the two are printed as a range is read as one."""
    q, raw = normalise(quote), normalise(value_raw)
    numbers = list(_TOKEN.finditer(raw))
    out: list[Figure | Unreadable] = []
    pairs, loose = {}, {}
    if other_bound:
        other = normalise(other_bound)
        pairs, loose = _joined(q, raw, other), _joined(q, raw, other, _LOOSE_SEPARATOR)
    for lo, hi in _spans(q, raw):
        try:
            if len(numbers) != 1:
                raise Unreadable(f"{value_raw!r} is not one plainly printed number")
            if (lo, hi) in pairs:
                out.append(_read_bound(q, raw, pairs[lo, hi]))
                continue
            if (lo, hi) in loose:
                raise Unreadable("the dash beside it may join a range or be a minus")
            start, end = (lo + i for i in numbers[0].span())
            if not any(t.span() == (start, end) for t in _TOKEN.finditer(q)):
                raise Unreadable("it is part of a longer number")
            out.append(_read(q, start, end, quoted=True))
        except Unreadable as reason:
            out.append(reason)
    return out


_SEPARATOR = rf"[{_DASH}]|\s+[{_DASH}]\s+|{_RANGE_WORD}"
# "£500m -£800m": two cells, or a range set with one space
_LOOSE_SEPARATOR = rf"\s+[{_DASH}]|[{_DASH}]\s+"


def _joined(quote: str, raw: str, other: str, separator: str = _SEPARATOR) -> dict:
    """Spans of ``raw`` that the quote prints in a range with ``other``, as
    (first bound's text, second bound's text, where the range starts and ends,
    whether ``raw`` is the first)."""
    out = {}
    for first, second, is_first in ((raw, other, True), (other, raw, False)):
        for m in re.finditer(
            rf"(?<!\d)(?<!\d[.,])({re.escape(first)})(?:{separator})({re.escape(second)})"
            r"(?!\d)(?![.,]\d)",
            quote,
        ):
            out[m.span(1 if is_first else 2)] = (m.span(1), m.span(2), is_first)
    return out


def prints_range(quote, one, other) -> bool:
    """Whether the quote prints the two values as one range: "£3-3.4bn",
    "£1 to £3 billion", "between 2% and 4%"."""
    return bool(_joined(normalise(quote), normalise(one), normalise(other)))


def _read_bound(quote: str, raw: str, pair: tuple) -> Figure:
    (lo1, hi1), (lo2, hi2), is_first = pair
    first, second = quote[lo1:hi1], quote[lo2:hi2]
    n1, n2 = _TOKEN.search(first), _TOKEN.search(second)
    if n1 is None or n2 is None:
        raise Unreadable("a range needs a number at each end")
    size1, size2 = _number(n1.group()), _number(n2.group())
    sign1, currency1 = _before(quote[:hi1], lo1 + n1.start(), lo1 + n1.end())
    # the separator is not the second bound's sign; its own printed sign is
    sign2, currency2 = _before(second, n2.start(), n2.end())
    scale1 = _after(first, n1.end())
    scale2 = _after(quote, lo2 + n2.end())
    if sign1 < 0 < sign2 and size2 and "+" not in second[: n2.start()]:
        raise Unreadable("one minus before a range may cover both numbers")
    if scale1 and not scale2:
        raise Unreadable("only the first number of the range has a scale")
    figure1 = Figure(
        sign1 * size1,
        scale1 or scale2,
        currency1 or currency2,
        shared_scale=scale2 is not None and scale1 is None,
    )
    figure2 = Figure(sign2 * size2, scale2, currency2 or currency1)
    if scale2 is None and not figure1.currency:
        for figure, lo, n in ((figure1, lo1, n1), (figure2, lo2, n2)):
            _refuse_period(quote, lo + n.start(), lo + n.end(), figure)
    return figure1 if is_first else figure2


def _fraction(text: str) -> float | None:
    """1.75 for "£1¾bn" and "£1 3/4 billion"; None when no fraction is printed."""
    m = re.search(rf"(?:(\d+)\s*)?([{_FRACTIONS}])", text)
    if m:
        return int(m[1] or 0) + unicodedata.numeric(m[2])
    m = re.search(r"(?:(\d+)\s+)?(\d+)/([1-9]\d*)", text)
    if m:
        return int(m[1] or 0) + int(m[2]) / int(m[3])
    return None


def same_number(value_raw: str, reading: str) -> bool:
    """Whether a stated reading keeps the one number the source prints. It may
    say what the sign, scale or fraction is; it may not change the size."""
    size = abs(parse(reading).value)
    raw = normalise(value_raw)
    fraction = _fraction(raw)
    if fraction is not None:
        return abs(size - fraction) < 0.006
    raw = re.sub(r"(?<=\d) (?=\d{3}(?!\d))", "", raw)  # "10 000"
    numbers = _TOKEN.findall(raw)
    if len(numbers) != 1:
        return False
    if _PLAIN_NUMBER.fullmatch(numbers[0]):
        return size == _number(numbers[0])
    # "1,2" or "80,0000": the separators have no one meaning
    whole, _, rest = (
        re.sub(r"[.,](?=.*[.,])", "", numbers[0]).replace(",", ".").partition(".")
    )
    return size in (float(whole + rest), float(f"{whole}.{rest}"))
