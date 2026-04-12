"""
Helpers for values coming from bulk / export flows (e.g. Excel cells that contain
human-readable text, not just raw numbers).
"""

import re
from typing import Union

Numberish = Union[int, float, str, None]


def parse_amount(value: Numberish) -> float:
    """
    Parse a monetary cell: plain numbers, or strings with labels/currency
    (e.g. 'Amount to credit 152.00 EUR', 'EUR 10.50').
    """
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    if not s:
        return 0.0
    # Thousands separators only; keeps '152.00' intact.
    normalized = s.replace(",", "")
    try:
        return float(normalized)
    except ValueError:
        pass
    m = re.search(r"-?\d+(?:\.\d+)?", normalized)
    if m:
        try:
            return float(m.group(0))
        except ValueError:
            return 0.0
    return 0.0
