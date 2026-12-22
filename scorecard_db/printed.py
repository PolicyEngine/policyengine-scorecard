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
import math
import re
import unicodedata
from dataclasses import dataclass


class Unreadable(ValueError):
    """The printed form has more than one meaning, or none this module knows.

    ``scale`` and ``currency`` are what is printed plainly beside the number even
    so: a stated reading may add what the print lacks, never override this."""

    scale: str | None = None
    currency: str | None = None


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
    **{
        code: ()
        for code in "CHF SEK NOK DKK JPY INR CNY HKD SGD ZAR KRW MXN BRL PLN".split()
    },
}
# A currency can also follow the number: "434 million euros".
_CURRENCY_WORDS = {
    "us dollars": "US$",
    "dollars": "$",
    "pounds sterling": "£",
    "sterling": "£",
    "euros": "€",
    "euro": "€",
    "francs": "CHF",
    "yen": "JPY",
    "rupees": "INR",
}

# A minus glyph counts only when it touches the number (or its currency) and
# nothing but a space or an opening mark stands before it. A soft hyphen is what
# some PDF text layers give for a minus.
_MINUS = "-−﹣－‐‑‒–⁻₋➖˗⁃֊\u00ad"
# An em dash is punctuation or a range, never plainly a minus.
_LONG_DASH = "—―﹘⸺⸻︱︲"
_DASH = _MINUS + _LONG_DASH
_OPENERS = "([{,;:|\"'“‘"
_NAMES = sorted(CURRENCIES, key=len, reverse=True)
_CURRENCY = re.compile(
    "(?:"
    + "|".join(
        # "fraud 434" does not print Australian dollars
        ("(?<![A-Za-z])" if name[0].isalpha() else "") + re.escape(name)
        for name in _NAMES
    )
    + ")$",
    re.IGNORECASE,
)
_CURRENCY_AFTER = re.compile(
    r"\s*(?P<name>"
    + "|".join([*_CURRENCY_WORDS, "€", *(n for n in _NAMES if n.isalpha())])
    + r")(?![A-Za-z0-9]|\s?\d)",
    re.IGNORECASE,
)
_FRACTIONS = "¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞"

# "9.75E-3", as spreadsheets and JSON print it
_EXPONENT = r"(?:[eE][-+−]?\d{1,3}(?!\w|\.\d))?"
_TOKEN = re.compile(
    rf"(?<!\d)(?<!\d[.,])(?:\d+(?:[.,]\d+)*|(?<![\w.])\.\d+){_EXPONENT}"
)
_PLAIN_NUMBER = re.compile(
    rf"(?:[1-9]\d{{0,2}}(?:,\d{{3}})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+){_EXPONENT}"
)

# "$64B" and "$1.2T" are billions and trillions only as an uppercase letter
# touching the number.
_SCALE = re.compile(
    r"(?:(?P<B>(?-i:B))|(?P<T>(?-i:T)))(?![a-z0-9])"
    r"|(?:\s*|-)(?:"
    r"(?P<bn>bn|bln|billion)|(?P<tn>tn|trn|trillion)|(?P<m>m(?!/m)|mn|mln|million)"
    r"|(?P<k>k(?!-\d)|thousand)"
    r"|(?P<pp>ppts?|pp|p\.p\.|per ?cent(?:age)?[ -](?:points?|pts?))"
    r"|(?P<pct>per ?cent)"
    r")(?![a-z0-9])"
    r"|\s*(?:(?P<pp2>%(?:[ -]?(?:points?|pts?)(?![a-z0-9])|p(?![a-z0-9.])))|(?P<pct2>%))",
    re.IGNORECASE,
)
_SCALE_NAMES = {"B": "bn", "T": "tn", "pp2": "pp", "pct2": "pct"}
# Words after a number that change its size and that no normalization covers.
_SCALE_WORDS = (
    "hundred|grand|thousands?|millions?|billions?|trillions?|bn|bln|tn|trn|mn|mln|mm|"
    "bil|mil|mio|mrd|crore|lakh|dozen|b|t|m(?!/m)|k(?!-\\d)|ppts?|pp|per ?cent|"
    "basis points?|bps?|pence|cents"
)
_OTHER_SCALE = re.compile(
    rf"[\s*†‡§]*-?(?:(?:{_SCALE_WORDS})(?![a-z0-9])"
    r"|\((?:in )?[£$€]?\s?(?:thousands?|['’]?000s?|millions?|billions?|trillions?)\))",
    re.IGNORECASE,
)
_AFTER = " ,.;:!?)]}\"'’”|…*†‡§"
_ABOUT = r"(?:up to|as much as|around|about|roughly|approximately|nearly|almost|some)"
_RANGE_WORD = rf"\s+(?:(?:to|and|or)(?:\s+{_ABOUT})?|up to)\s+"
_THOUSANDS_SPACES = "\u00a0\u2007\u2008\u2009\u200a\u202f"


def normalise(text) -> str:
    """One spelling for what carries no meaning: entities, zero-width characters,
    variation selectors, runs of space, thousands set with a fixed space or an
    apostrophe, a raised decimal point, and a superscript footnote after a word."""
    s = html.unescape(str(text)).replace("\u2044", "/")
    s = re.sub(
        rf"(?<![\d.,])\d{{1,3}}(?:[{_THOUSANDS_SPACES}'’]\d{{3}})+(?!\d)",
        lambda m: re.sub(r"\D", ",", m.group()),
        s,
    )
    s = re.sub(r"(?<=\d)·(?=\d)", ".", s)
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
    return float(token.replace(",", "").replace("−", "-"))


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
        r"(?<![\w-])(?:minus|negative)(?P<more>(?: [a-z]+){0,3})$",
        touching,
        re.IGNORECASE,
    )
    if word and spaced:
        about = r"(?: (?:about|around|roughly|approximately|some))?"
        if not re.fullmatch(about, word["more"], re.IGNORECASE):
            raise Unreadable(f"{word.group()!r} before it may give its sign")
        if re.search(r"\d\S*\s+$", touching[: word.start()]):
            raise Unreadable("'minus' before it may subtract it from another figure")
        return -1, currency
    if re.search(rf"[{_DASH}]\s?(?:c|ca|circa|approx)\.?$", touching, re.IGNORECASE):
        raise Unreadable("a dash before the abbreviation may be a minus")
    if re.search(rf"\(\s?[{_DASH}]\s?\)$", touching):
        raise Unreadable("a dash in brackets before it may be a minus")
    if currency is None and re.search(r"[£$€]\s?\d{1,3}(?: \d{3})* $", left):
        if re.match(r"\d{3}(?!\d)", text[start:end]):
            raise Unreadable("it may be the end of a longer number")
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
    # "(£434m*)", "(434 [1])", "(£434m a year)"
    inside = r"[*†‡§]+|\[\w{1,3}\]|a year|per year|per annum|p\.a\.|pa|a"
    return re.match(rf"\s*(?:{inside})?\s*\)", after) is not None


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
        _refuse_accounting(tail)
        return _SCALE_NAMES.get(name, name)
    _refuse_accounting(after)
    if re.match(r"\s*[×x·*]\s*10\s*(?:\^|\*\*|[⁰¹²³⁴⁵⁶⁷⁸⁹])", after):
        raise Unreadable("a power of ten follows it")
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


def _refuse_accounting(after: str) -> None:
    if re.match(r"\s?(?:CR|DR)(?![A-Za-z0-9])", after):
        raise Unreadable("CR or DR after it gives its sign")


def _beside(text: str, start: int, end: int) -> tuple[str | None, str | None]:
    """The scale and currency printed beside a number that is not plain."""
    after = text[end:].lstrip(")")
    found = _SCALE.match(after)
    if not found:
        # "£1–3bn": printed once, after the second number
        partner = re.match(rf"(?:{_SEPARATOR})[^\s\d]{{0,4}}\s?{_TOKEN.pattern}", after)
        found = partner and _SCALE.match(after[partner.end() :])
    name = found.lastgroup if found else None
    before = _CURRENCY.search(text[:start].rstrip(f" (+~≈{_DASH}"))
    currency = before.group().upper() if before else _currency_after(text, end)
    return _SCALE_NAMES.get(name, name), currency


def _currency_after(text: str, end: int) -> str | None:
    after = text[end:].lstrip(")")
    scale = _SCALE.match(after)
    found = _CURRENCY_AFTER.match(after, scale.end() if scale else 0)
    if not found:
        return None
    name = found["name"]
    return _CURRENCY_WORDS.get(name.lower(), name.upper())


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
    try:
        size = _number(text[start:end])
        sign, currency = _before(text, start, end)
        currency = currency or _currency_after(text, end)
        figure = Figure(sign * size if size else 0.0, _after(text, end), currency)
        if quoted:
            _refuse_period(text, start, end, figure)
    except Unreadable as reason:
        reason.scale, reason.currency = _beside(text, start, end)
        raise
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
    """Where a normalised quote prints ``raw``. Every number in ``raw`` is a whole
    number of the quote, not part of a longer one or the end of a period label.
    One minus glyph stands for another."""
    tail = rf"(?!\s?[{_FRACTIONS}])(?!\s\d+/\d)" if raw[-1:].isdigit() else ""
    pattern = "".join(f"[{_MINUS}]" if c in _MINUS else re.escape(c) for c in raw)
    printed = {t.span() for t in _TOKEN.finditer(quote)}
    own = [t.span() for t in _TOKEN.finditer(raw)]
    out = []
    for m in re.finditer(pattern + tail, quote):
        spans = [(m.start() + lo, m.start() + hi) for lo, hi in own]
        if printed.issuperset(spans) and not (
            len(spans) == 1 and _ends_a_period(quote, *spans[0])
        ):
            out.append(m.span())
    return out


def _ends_a_period(text: str, start: int, end: int) -> bool:
    label = re.search(rf"(?<!\d)(\d{{4}})[{_DASH}/]$", text[:start])
    return bool(label and _next_year(label[1], text[start:end]))


_LABEL = re.compile(
    r"(?P<currency>£|\$|€|\b(?:GBP|USD|EUR))\s?(?:in )?(?:(?P<k>k|thousands?|['’]?000s?)|(?P<m>mn?|millions?)"
    r"|(?P<bn>bn|billions?)|(?P<tn>tn|trillions?))(?![a-z0-9])",
    re.IGNORECASE,
)


def labels(quote) -> set[tuple[str, str]]:
    """The currency and scale each heading or label gives, as in "Exchequer impact
    (£ million)"."""
    return {
        (m["currency"].upper(), m.lastgroup or "")
        for m in _LABEL.finditer(normalise(quote))
    }


def same_size(quote, size: float) -> list[Figure | Unreadable]:
    """Each figure of this size that the quote prints with a scale or currency."""
    q = normalise(quote)
    out: list[Figure | Unreadable] = []
    for token in _TOKEN.finditer(q):
        try:
            if _number(token.group()) != size:
                continue
            figure = _read(q, *token.span(), quoted=True)
        except Unreadable as reason:
            if reason.scale or reason.currency:
                out.append(reason)
            continue
        if figure.scale or figure.currency:
            out.append(figure)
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
    "£1 to £3 billion", "between 2% and 4%". Words that also join two separate
    figures do not count: "£1bn and £3bn respectively", "£1bn or £3bn", "rose
    from £1bn to £3bn". Nor does a pair that runs down ("37% to 33%")."""
    q, raw = normalise(quote), normalise(one)
    for pair in _joined(q, raw, normalise(other)).values():
        (lo1, hi1), (lo2, _), is_first = pair
        joiner = q[hi1:lo2].split()[:1]
        lead = q[:lo1].lower()
        if joiner == ["or"]:
            continue
        if joiner == ["and"] and not re.search(rf"\bbetween\s+(?:{_ABOUT}\s+)?$", lead):
            continue
        if joiner in (["to"], ["up"]) and re.search(r"\bfrom\s+$", lead):
            if not re.search(r"\brang\w*\s+from\s+$", lead):
                continue
        try:
            first = _size(_read_bound(q, raw, (*pair[:2], True)))
            second = _size(_read_bound(q, raw, (*pair[:2], False)))
        except Unreadable:
            return True
        if not (first > second and abs(first) > abs(second)):
            return True
    return False


_MULTIPLE = {"k": 1e3, "m": 1e6, "bn": 1e9, "tn": 1e12}


def _size(figure: Figure) -> float:
    return figure.value * _MULTIPLE.get(figure.scale or "", 1)


def _read_bound(quote: str, raw: str, pair: tuple) -> Figure:
    (lo1, hi1), (lo2, _), is_first = pair
    try:
        return _bounds(quote, pair)[0 if is_first else 1]
    except Unreadable as reason:
        n = _TOKEN.search(raw)
        at = lo1 if is_first else lo2
        if n:
            reason.scale, reason.currency = _beside(quote, at + n.start(), at + n.end())
        raise


def _bounds(quote: str, pair: tuple) -> tuple[Figure, Figure]:
    (lo1, hi1), (lo2, hi2), _ = pair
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
    return figure1, figure2


def _fraction(text: str) -> float | None:
    """1.75 for "£1¾bn" and "£1 3/4 billion"; None when no fraction is printed."""
    m = re.search(rf"(?:(\d+)\s*)?([{_FRACTIONS}])", text)
    if m:
        return int(m[1] or 0) + unicodedata.numeric(m[2])
    m = re.search(r"(?:(\d+)\s+)?(\d+)/([1-9]\d*)", text)
    if m:
        return int(m[1] or 0) + int(m[2]) / int(m[3])
    return None


_COUNTS = {
    word: float(n)
    for n, words in enumerate(
        "zero|no|nil|none one two three four five six seven eight nine ten eleven "
        "twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
    )
    for word in words.split("|")
}
_COUNTS |= {
    word: 10.0 * n
    for n, word in enumerate(
        "twenty thirty forty fifty sixty seventy eighty ninety".split(), 2
    )
}
_PARTS = {"half": 1 / 2, "halves": 1 / 2}
_PARTS |= {
    word + plural: 1 / n
    for word, n in (("third", 3), ("quarter", 4), ("fifth", 5), ("sixth", 6))
    + (("eighth", 8), ("tenth", 10))
    for plural in ("", "s")
}
_POWERS = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}


def _in_words(text: str) -> float | None:
    """The number printed in words: 500,000 for "half a million children", 0.75
    for "three quarters", 0.25 for "one in four" or "1 in 4"."""
    text = text.lower()
    word = "|".join([r"\d+", *_COUNTS])
    share = re.search(rf"\b({word}) (?:in|out of) (?:every )?({word})\b", text)
    if share:
        top, bottom = (
            float(w) if w.isdigit() else _COUNTS[w] for w in share.group(1, 2)
        )
        return top / bottom if bottom else None
    if re.search(r"\d", text):
        return None
    total = current = None
    before = ["", ""]
    for w in re.findall(r"[a-z]+", text):
        if w in _COUNTS:
            current = (current or 0) + _COUNTS[w]
        elif w == "hundred":
            current = (1 if current is None else current) * 100
        elif w in _PARTS:
            if current is None:
                current = _PARTS[w]
            elif "and" in before:  # "one and a half"
                current += _PARTS[w]
            else:
                current *= _PARTS[w]
        elif w in _POWERS:
            total = (total or 0) + (1 if current is None else current) * _POWERS[w]
            current = None
        elif w not in ("a", "an", "of", "and") and (current, total) != (None, None):
            break
        before = [before[1], w]
    return None if (current, total) == (None, None) else (total or 0) + (current or 0)


def same_number(value_raw: str, reading: str) -> bool:
    """Whether a stated reading keeps the one number the source prints. It may
    say what the sign, scale or fraction is, or put a number printed in words, in
    pence or in basis points into figures. It may not change the size."""
    figure = parse(reading)
    size = abs(figure.value)
    raw = normalise(value_raw)
    worded = _in_words(raw)
    if worded is not None:
        if math.isclose(abs(_size(figure)), worded, rel_tol=1e-9):
            return True
        # a share, as a fraction or a percentage: "two-thirds" is 66.7%
        share = size / 100 if figure.scale == "pct" else size
        return (
            worded < 1 and figure.scale in ("pct", None) and abs(share - worded) < 6e-4
        )
    fraction = _fraction(raw)
    if fraction is not None:
        return abs(size - fraction) < 0.006
    raw = re.sub(r"(?<=\d) (?=\d{3}(?!\d))", "", raw)  # "10 000"
    numbers = _TOKEN.findall(raw)
    if len(numbers) != 1:
        return False
    if _PLAIN_NUMBER.fullmatch(numbers[0]):
        number = _number(numbers[0])
        hundredths = re.search(
            r"\d\s?(?:(?P<pence>p|pence|cents)|basis points?|bps?)(?![a-z])", raw, re.I
        )
        if hundredths and math.isclose(size, number / 100):
            wanted = figure.currency if hundredths["pence"] else figure.scale == "pp"
            return bool(wanted)
        if hundredths:  # "1p on income tax" is one percentage point
            points = hundredths["pence"] and figure.scale in ("pp", "pct")
            return size == number and bool(points)
        return size == number
    # "1,2" or "80,0000": the separators have no one meaning
    whole, _, rest = (
        re.sub(r"[.,](?=.*[.,])", "", numbers[0]).replace(",", ".").partition(".")
    )
    return size in (float(whole + rest), float(f"{whole}.{rest}"))


# --- for the reviewer -------------------------------------------------------------

_ONE_SIDED = re.compile(
    r"\b(?:up to|at least|at most|(?:no |not )?(?:more|less) than|over|under|above|below|"
    r"nearly|almost)\s*$",
    re.IGNORECASE,
)
_PER_PERIOD = re.compile(
    r"^\s*(?:\+(?!\s?\d)|(?:a|per|each|every) (?:month|week|day|quarter)\b|p[wm]\b"
    r"|(?:a year )?(?:over|across) (?:the )?(?:next |last |first )?[\w-]+ years\b)",
    re.IGNORECASE,
)


def qualifiers(quote, value_raw) -> list[str]:
    """Words beside the figure that make it something other than one year's point
    estimate: "up to", "a month", "over five years"."""
    q, raw = normalise(quote), normalise(value_raw)
    found = set()
    for lo, _ in _spans(q, raw):
        number = _TOKEN.search(raw)
        if number is None:
            continue
        start, end = lo + number.start(), lo + number.end()
        left = _CURRENCY.sub("", q[:start].rstrip()).rstrip(f" (+{_DASH}")
        scale = _SCALE.match(q, end)
        before = _ONE_SIDED.search(left)
        after = _PER_PERIOD.match(q[scale.end() if scale else end :])
        found |= {m.group().strip().lower() for m in (before, after) if m}
    return sorted(found)


def context(quote, value_raw, width: int = 45) -> str:
    """The first place the quote prints the value, marked, with what is around it."""
    q, raw = normalise(quote), normalise(value_raw)
    spans = _spans(q, raw)
    if not spans:
        return q if len(q) <= 2 * width else q[: 2 * width] + "…"
    lo, hi = spans[0]
    left, right = max(0, lo - width), hi + width
    return (
        f"{'…' if left else ''}{q[left:lo]}«{q[lo:hi]}»{q[hi:right]}"
        f"{'…' if right < len(q) else ''}"
    )
