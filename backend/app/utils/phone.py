"""Shared phone-number normalization for parent portal identity matching."""

import re
from typing import Optional


def normalize_phone_number(raw: Optional[str]) -> Optional[str]:
    """Normalize an Indian mobile number to bare 10 digits.

    Accepts "+91 98765-43210", "09876543210" and "9876543210", all of which
    normalize to "9876543210". Returns None when the number is missing or does
    not resolve to exactly ten digits.
    """
    if raw is None:
        return None
    text = str(raw).strip()
    if text.endswith(".0"):
        text = text[:-2]
    digits = re.sub(r"\D", "", text)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) != 10:
        return None
    return digits
