import re
from typing import Literal

_BASE_UNIT = r"(?:ml|millilitres?|milliliters?|litres?|liters?|l|kgs?|kilograms?|gms?|grams?|g|pcs|pieces?|pc)"
_PACK_OF_RE = re.compile(r"^pack\s+of\s+(?P<count>\d+(?:\.\d+)?)$")
_PACK_COUNT_RE = re.compile(r"^(?P<count>\d+(?:\.\d+)?)\s*packs?$")
_MULTI_RE = re.compile(
    rf"^(?P<count>\d+(?:\.\d+)?)\s*[x×]\s*(?P<amount>\d+(?:\.\d+)?)\s*(?P<unit>{_BASE_UNIT})$"
)
_PLAIN_RE = re.compile(rf"^(?P<amount>\d+(?:\.\d+)?)\s*(?P<unit>{_BASE_UNIT})$")

_CONVERSIONS: dict[str, tuple[float, str]] = {
    "ml": (1.0, "ml"),
    "millilitre": (1.0, "ml"),
    "millilitres": (1.0, "ml"),
    "milliliter": (1.0, "ml"),
    "milliliters": (1.0, "ml"),
    "l": (1000.0, "ml"),
    "litre": (1000.0, "ml"),
    "litres": (1000.0, "ml"),
    "liter": (1000.0, "ml"),
    "liters": (1000.0, "ml"),
    "g": (1.0, "g"),
    "gm": (1.0, "g"),
    "gms": (1.0, "g"),
    "gram": (1.0, "g"),
    "grams": (1.0, "g"),
    "kg": (1000.0, "g"),
    "kgs": (1000.0, "g"),
    "kilogram": (1000.0, "g"),
    "kilograms": (1000.0, "g"),
    "pc": (1.0, "pc"),
    "pcs": (1.0, "pc"),
    "piece": (1.0, "pc"),
    "pieces": (1.0, "pc"),
}


def parse_pack_size(text: str | None) -> tuple[float, str] | None:
    """Return (total_amount, base_unit) with base_unit in ml/g/pc."""
    if not text:
        return None

    normalized = re.sub(r"\s+", " ", text.strip().lower())
    if not normalized:
        return None

    match = _PACK_OF_RE.match(normalized) or _PACK_COUNT_RE.match(normalized)
    if match is not None:
        return float(match.group("count")), "pc"

    match = _MULTI_RE.match(normalized)
    if match is not None:
        factor, base_unit = _CONVERSIONS[match.group("unit")]
        amount = float(match.group("count")) * float(match.group("amount"))
        return amount * factor, base_unit

    match = _PLAIN_RE.match(normalized)
    if match is not None:
        factor, base_unit = _CONVERSIONS[match.group("unit")]
        return float(match.group("amount")) * factor, base_unit

    return None


def _format_rate(value: float) -> str:
    formatted = f"{value:.1f}"
    return formatted[:-2] if formatted.endswith(".0") else formatted


def compute_unit_price(
    price: float, pack_size: str | None
) -> tuple[str | None, float | None, str | None]:
    """Return (display, comparable_value, basis) for a pack, or Nones."""
    parsed = parse_pack_size(pack_size)
    if parsed is None or price <= 0:
        return None, None, None

    amount, base_unit = parsed
    if amount <= 0:
        return None, None, None

    if base_unit == "ml":
        value = price * 1000.0 / amount
        basis: Literal["L", "kg", "pc"] = "L"
    elif base_unit == "g":
        value = price * 1000.0 / amount
        basis = "kg"
    else:
        value = price / amount
        basis = "pc"

    return f"₹{_format_rate(value)}/{basis}", value, basis
