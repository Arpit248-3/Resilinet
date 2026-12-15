"""Conservative counts for a single matched noun. Never sum subgroups."""

import re
from dataclasses import dataclass

_SMALL = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_VALUES = {word: n for n, word in enumerate(_SMALL)}
_VALUES.update({word: n * 10 for n, word in enumerate(_TENS, 2)})
_ONES = "|".join(_SMALL[1:10])
_NUM = rf"(?:\d+(?:\.\d+)?|(?:{'|'.join(_TENS)})(?:[ -](?:{_ONES}))?|{'|'.join(_SMALL)})"
_UNIT = (r"litres?|liters?|ml|l|kg|kilograms?|grams?|g|bags?|bottles?|boxes?|box|"
         r"packs?|packets?|kits?|portions?|meals?|doses?|tablets?|tents?|blankets?|units?")
_BEFORE = re.compile(
    rf"\b(?P<n>{_NUM})\s*(?P<unit>{_UNIT})?\s*(?:of\s+)?"
    r"(?:(?:are|were|is|more|drinking|clean|fresh|affected|injured|small|young|trapped)\s+)*$"
)
_AFTER = re.compile(
    rf"^\s*(?:needed\s*)?(?:[:=x]\s*)?(?P<n>{_NUM})\s*(?P<unit>{_UNIT})?\b"
)
_APPROX = re.compile(
    r"\b(?:about|around|maybe|roughly|approx(?:imately)?|nearly|possibly|some|several|"
    r"many|few|dozens?|over|under|between|hundred|thousand|at least|up to|more than|"
    r"less than|unknown|unsure|probably|another|plus)\s*$"
)
_RANGE = re.compile(rf"\b{_NUM}\s*(?:[-–—/~+]|to|or|and|,)\s*$")
_UNITS = {
    "l": "litre", "liter": "litre", "liters": "litre", "litres": "litre",
    "kilogram": "kg", "kilograms": "kg", "boxes": "box",
}


@dataclass(frozen=True)
class Quantity:
    count: int | None = None
    unit: str | None = None
    ambiguous: bool = False


def _number(raw: str) -> int | None:
    if raw.isdecimal():
        return int(raw) if len(raw) <= 7 else None
    if "." in raw:
        return None
    return sum(_VALUES[word] for word in raw.replace("-", " ").split())


def quantity_before_or_after(left: str, right: str, *, people: bool) -> Quantity:
    """Use a directly attached integer. Avoid ranges, estimates and cross-unit guesses."""
    match = _BEFORE.search(left)
    if match:
        prefix = left[:match.start()]
        suffix = right
    else:
        if _APPROX.search(left) or re.search(r"\d+\s*\+\s*$", left):
            return Quantity(ambiguous=True)
        # A following number can belong to the next noun, e.g. "food for 8 people".
        match = _AFTER.match(right)
        if not match:
            return Quantity()
        prefix = ""
        suffix = right[match.end():]
        if re.match(rf"\s*(?:[-–—/+]|to|or)\s*{_NUM}\b", suffix):
            return Quantity(ambiguous=True)
        if not match["unit"] and not re.match(r"\s*(?:$|[,.]|and\b|needed\b|please\b)", suffix):
            return Quantity()
    raw_unit = match["unit"]
    if not people and not raw_unit and (unit_after := re.match(rf"\s+({_UNIT})\b", right)):
        raw_unit = unit_after[1]
    if people and raw_unit:
        return Quantity()
    count = _number(match["n"])
    if (count is None or _APPROX.search(prefix) or _RANGE.search(prefix)
            or re.search(r"[\d./+-]$", prefix) or re.match(r"\s*(?:or so|or more)\b", suffix)):
        return Quantity(ambiguous=True)
    unit = "people" if people else None
    if raw_unit:
        unit = _UNITS.get(raw_unit, raw_unit.removesuffix("s"))
    return Quantity(count, unit)


_SUBSET_SUBJECT_LEFT = re.compile(
    rf"\b(?P<n>{_NUM})\s+(?:people|persons?|residents?|villagers?|patients?|elderly|seniors?|children|kids)\s+"
    r"(?:also\s+)?(?:require[sd]?|need(?:s|ed|ing)?|await(?:ing|s)?|in\s+need\s+of)\s+"
    r"(?:urgent\s+|immediate\s+)?$"
)


def subset_people_quantity(left: str) -> Quantity:
    """Extract headcount from '<N> person(s) requires/needs ...' prefixes for subset needs."""
    match = _SUBSET_SUBJECT_LEFT.search(left)
    if not match:
        return Quantity()
    prefix = left[:match.start()]
    count = _number(match["n"])
    if count is None or _APPROX.search(prefix) or _RANGE.search(prefix) or re.search(r"[\d./+-]$", prefix):
        return Quantity(ambiguous=True)
    return Quantity(count, "people")
