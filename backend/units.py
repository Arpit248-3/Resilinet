"""Exact fixed-precision quantity and resource unit validation without binary floats."""

from decimal import Decimal, InvalidOperation
from typing import Literal

from backend.errors import Problem

Unit = Literal["piece", "mL", "L", "g", "kg"]
BaseUnit = Literal["piece", "mL", "g"]

SCALE_FACTORS: dict[tuple[str, str], int] = {
    ("piece", "piece"): 1,
    ("mL", "mL"): 1,
    ("L", "mL"): 1000,
    ("g", "g"): 1,
    ("kg", "g"): 1000,
}

MAX_BASE_QUANTITY = 1_000_000_000


def parse_exact_decimal(raw: object) -> Decimal:
    """Parse an integer or decimal string strictly, rejecting bools, floats, and non-finite inputs."""
    if isinstance(raw, bool):
        raise ValueError("Boolean quantity is invalid")
    if isinstance(raw, float):
        raise ValueError("Binary floating-point quantities are not permitted")
    if isinstance(raw, int):
        return Decimal(raw)
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped or stripped != raw or any(ch in stripped for ch in ("e", "E")):
            raise ValueError("Invalid decimal quantity format")
        try:
            dec = Decimal(stripped)
        except InvalidOperation as exc:
            raise ValueError("Invalid decimal quantity") from exc
        if not dec.is_finite():
            raise ValueError("Quantity must be finite")
        return dec
    raise ValueError("Unsupported quantity type")


def validate_exact_input(raw: object, *, allow_negative: bool = False) -> int | str:
    """Pydantic validator helper ensuring JSON numbers never silently pass as binary floats."""
    dec = parse_exact_decimal(raw)
    if dec == 0 or (not allow_negative and dec < 0):
        raise ValueError(
            "Quantity must be positive" if not allow_negative else "Quantity cannot be zero"
        )
    return raw if isinstance(raw, (int, str)) else int(dec)


def to_base_units(
    raw: int | str,
    given_unit: str | None,
    resource_unit: str,
    *,
    allow_negative: bool = False,
) -> int:
    """Convert an exact integer/decimal string into exact base integer units or raise Problem(422)."""
    try:
        dec = parse_exact_decimal(raw)
    except ValueError as exc:
        raise Problem(422, "invalid_request") from exc

    unit = given_unit or resource_unit
    factor = SCALE_FACTORS.get((unit, resource_unit))
    if factor is None:
        raise Problem(422, "incompatible_unit")

    scaled = dec * factor
    if scaled != scaled.to_integral_value():
        raise Problem(422, "indivisible_quantity")

    qty = int(scaled)
    if qty == 0 or (not allow_negative and qty < 0):
        raise Problem(422, "invalid_request")
    if abs(qty) > MAX_BASE_QUANTITY:
        raise Problem(422, "invalid_request")
    return qty
