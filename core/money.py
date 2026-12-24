"""Indian currency/number formatting helpers used across the app.

The UI renders the rupee symbol as an SVG icon (see ``money_tags.inr_icon``),
while plain-text exports (WhatsApp, PDF, Excel strings, messages) use
``Rs.`` because they cannot render inline SVG.
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CURRENCY_TEXT = "Rs."

# Excel/LibreOffice custom number formats for Indian digit grouping.
EXCEL_INR_FORMAT_2 = (
    '[>=10000000]"Rs. "##\\,##\\,##\\,##0.00;'
    '[>=100000]"Rs. "##\\,##\\,##0.00;'
    '"Rs. "##,##0.00'
)
EXCEL_INR_FORMAT_0 = (
    '[>=10000000]"Rs. "##\\,##\\,##\\,##0;'
    '[>=100000]"Rs. "##\\,##\\,##0;'
    '"Rs. "##,##0'
)
EXCEL_NUMBER_FORMAT_2 = (
    "[>=10000000]##\\,##\\,##\\,##0.00;"
    "[>=100000]##\\,##\\,##0.00;"
    "##,##0.00"
)
EXCEL_NUMBER_FORMAT_0 = (
    "[>=10000000]##\\,##\\,##\\,##0;"
    "[>=100000]##\\,##\\,##0;"
    "##,##0"
)


def group_indian(int_digits):
    """Group an integer digit string with Indian commas (last 3, then 2s)."""
    if len(int_digits) <= 3:
        return int_digits
    last3 = int_digits[-3:]
    rest = int_digits[:-3]
    groups = []
    while len(rest) > 2:
        groups.insert(0, rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.insert(0, rest)
    return ",".join(groups + [last3])


def _to_decimal(value):
    if value is None or value == "":
        return None
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _parse_decimals(decimals):
    if decimals is None or decimals == "":
        return None
    try:
        return int(decimals)
    except (TypeError, ValueError):
        return None


def indian_number(value, decimals=None):
    """Format a numeric value with Indian digit grouping (no symbol).

    - ``decimals=None``: preserve the value's own decimal digits.
    - ``decimals`` >= 0: fixed number of decimal places (half-up rounding).
    - ``decimals`` < 0: like Django's floatformat negative arg — show up to
      ``abs(decimals)`` decimals only when the value is not a whole number.
    - ``None``/empty/invalid values return ``''`` (same as floatformat).
    """
    if value is None or value == "":
        return ""
    d = _to_decimal(value)
    if d is None:
        return ""

    places = _parse_decimals(decimals)

    if places is None:
        # Preserve original precision (e.g. Decimal('1234.50') -> 1234.50).
        s = format(d, "f")
        sign = ""
        if s.startswith("-"):
            sign, s = "-", s[1:]
        if "." in s:
            int_part, frac_part = s.split(".", 1)
            return f"{sign}{group_indian(int_part)}.{frac_part}"
        return f"{sign}{group_indian(s)}"

    use_places = abs(places)
    if places < 0:
        # Negative floatformat semantics: drop .00 for whole numbers.
        if d == d.to_integral_value():
            use_places = 0

    quant = Decimal(1).scaleb(-use_places)  # 1, 0.1, 0.01, ...
    try:
        rounded = d.quantize(quant, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        rounded = d
    if rounded == 0:
        rounded = abs(rounded)

    negative = rounded < 0
    s = format(abs(rounded), "f")
    if use_places:
        int_part, frac_part = s.split(".", 1)
        frac_part = frac_part.ljust(use_places, "0")[:use_places]
        body = f"{group_indian(int_part)}.{frac_part}"
    else:
        body = group_indian(s)
    return f"-{body}" if negative else body


def format_inr(value, decimals=2, with_symbol=True):
    """Format a value for plain-text contexts (PDFs, messages, exports)."""
    number = indian_number(value, decimals)
    if not number:
        return ""
    if not with_symbol:
        return number
    return f"{CURRENCY_TEXT} {number}"
