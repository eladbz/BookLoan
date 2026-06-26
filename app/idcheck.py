"""Israeli national ID (תעודת זהות) handling — §4.1 and §5.2.

IDs are 9-character strings with leading zeros preserved, never integers. The
last digit is a check digit computed with the Israeli variant of the Luhn
algorithm.
"""
import re


def normalize_id(raw) -> str:
    """Strip non-digits and left-pad to 9 characters.

    Returns the normalized string. It may be longer than 9 if the input had more
    than 9 digits — callers validate length separately.
    """
    if raw is None:
        return ''
    digits = re.sub(r'\D', '', str(raw))
    if not digits:
        return ''
    return digits.zfill(9)


def is_valid_israeli_id(raw) -> bool:
    """True if `raw` normalizes to a 9-digit, Luhn-valid Israeli ID (§5.2)."""
    nid = normalize_id(raw)
    if len(nid) != 9 or not nid.isdigit():
        return False
    total = 0
    for i, ch in enumerate(nid):
        n = int(ch) * (1 if i % 2 == 0 else 2)
        if n > 9:
            n -= 9
        total += n
    return total % 10 == 0
