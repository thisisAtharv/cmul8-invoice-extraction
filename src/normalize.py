"""Field normalization utilities grounded in the 200-doc dev exploration."""

from __future__ import annotations

import re
from datetime import date

MONTH_MAP = {
    "JAN": 1,
    "JANUARY": 1,
    "FEB": 2,
    "FEBRUARY": 2,
    "MAR": 3,
    "MARCH": 3,
    "APR": 4,
    "APRIL": 4,
    "MAY": 5,
    "JUN": 6,
    "JUNE": 6,
    "JUL": 7,
    "JULY": 7,
    "AUG": 8,
    "AUGUST": 8,
    "SEP": 9,
    "SEPT": 9,
    "SEPTEMBER": 9,
    "OCT": 10,
    "OCTOBER": 10,
    "NOV": 11,
    "NOVEMBER": 11,
    "DEC": 12,
    "DECEMBER": 12,
}

# Historical INV-CDIP invoices are from the 1960s-2000s.
# Map 2-digit years <= 29 to 20xx and >= 30 to 19xx.
def _expand_year(y: int) -> int:
    if y >= 100:
        return y
    return 2000 + y if y <= 29 else 1900 + y


def _safe_iso(year: int, month: int, day: int) -> str | None:
    try:
        return date(_expand_year(year), month, day).isoformat()
    except ValueError:
        return None


def normalize_date(raw: str | None) -> str | None:
    """Normalize common US/historical invoice date strings to ``YYYY-MM-DD``.

    Returns the stripped raw string if no date pattern matches, or ``None`` if empty.
    """
    if raw is None:
        return None
    s = re.sub(r"\s+", " ", str(raw).strip())
    if not s:
        return None

    # Already ISO YYYY-MM-DD
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", s)
    if m:
        iso = _safe_iso(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if iso:
            return iso

    # Numeric MM/DD/YY(YY), MM-DD-YY(YY), MM.DD.YY(YY), or "3 31 80"
    m = re.match(r"^(\d{1,2})[/\-.\s]+(\d{1,2})[/\-.\s]+(\d{2,4})$", s)
    if m:
        iso = _safe_iso(int(m.group(3)), int(m.group(1)), int(m.group(2)))
        if iso:
            return iso

    # "Month DD, YYYY", "Oct. 27. 1977", "MAR25/85"
    m = re.match(r"^([A-Za-z]+)\.?\s*[/\-\s]?\s*(\d{1,2})[.,/\-\s]+\s*(\d{2,4})$", s)
    if m:
        mon = MONTH_MAP.get(m.group(1).upper())
        if mon:
            iso = _safe_iso(int(m.group(3)), mon, int(m.group(2)))
            if iso:
                return iso

    # "DD Month YYYY" or "DD-MON-YY"
    m = re.match(r"^(\d{1,2})[\s\-/.]+([A-Za-z]+)\.?[\s\-/.,]+(\d{2,4})$", s)
    if m:
        mon = MONTH_MAP.get(m.group(2).upper())
        if mon:
            iso = _safe_iso(int(m.group(3)), mon, int(m.group(1)))
            if iso:
                return iso

    return s.upper()


def normalize_amount(raw: str | None) -> str | None:
    """Normalize currency/amount strings to fixed 2-decimal format (e.g. ``'1000.00'``).

    Handles dev-observed quirks: leading ``$``, spaces after commas (``'$1, 000.00'``),
    trailing tax markers (``'10.00T'``), leading dot (``'.00'``), trailing dot
    (``'$3,000.'``), single decimal (``'48.1'``), and integers (``'100'``).
    """
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None

    negative = False
    upper = s.upper()
    if ("(" in s and ")" in s) or "CR" in upper or s.startswith("-"):
        negative = True

    # Remove currency markers, trailing tax flags, parentheses, and spaces
    cleaned = upper.replace("$", "").replace("USD", "")
    cleaned = re.sub(r"\bCR\b", "", cleaned)
    cleaned = re.sub(r"[()\s]", "", cleaned)
    cleaned = re.sub(r"[A-Z]+$", "", cleaned)  # e.g. trailing 'T' in '10.00T'
    cleaned = cleaned.replace(",", "")
    cleaned = cleaned.removeprefix("-")

    if cleaned.startswith("."):
        cleaned = "0" + cleaned
    cleaned = cleaned.removesuffix(".")

    if re.match(r"^\d+(\.\d+)?$", cleaned):
        value = float(cleaned)
        if negative and value != 0:
            return f"-{value:.2f}"
        return f"{value:.2f}"

    return s


def normalize_invoice_number(raw: str | None) -> str | None:
    """Normalize invoice number by trimming whitespace/outer punctuation and uppercasing."""
    if raw is None:
        return None
    s = re.sub(r"\s+", "", str(raw).strip().upper())
    s = s.strip(".:;#")
    return s or None


def normalize_field_value(field: str, raw: str | None) -> str | None:
    """Dispatch field value normalization based on canonical field name."""
    if field in {"invoice_date", "due_date"}:
        return normalize_date(raw)
    if field in {"total_amount", "total_tax", "amount_due"}:
        return normalize_amount(raw)
    if field == "invoice_number":
        return normalize_invoice_number(raw)
    if raw is None:
        return None
    s = re.sub(r"\s+", " ", str(raw).strip())
    return s or None
