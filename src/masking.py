"""Hide personal data in ticket text before it is sent to the LLM.

Run from the project root to check it:  python -m src.masking
"""
import re

# name@example.com
EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

# 10-digit phone numbers, with an optional country code and the usual groupings:
# 9876543210, 98765 43210, 987-654-3210, +91-90000-00011.
# The groupings are fixed on purpose, so dates like 2026-09-25 and ticket IDs like INC00072 are left alone.
PHONE_PATTERN = re.compile(
    r"(?<![\w+])(?:\+\d{1,3}[ -]?)?(?:\d{10}|\d{5}[ -]\d{5}|\d{3}[ -]\d{3}[ -]\d{4})(?!\w)"
)

# EMP-0192, EMP0192, emp-0192
EMPLOYEE_ID_PATTERN = re.compile(r"\bEMP-?\d{3,6}\b", re.IGNORECASE)


def mask(text: str) -> str:
    """Takes any text, for example a ticket description.
    Returns the same text with emails, phone numbers and employee IDs replaced by [EMAIL], [PHONE], [EMP_ID]."""
    if not text:
        return text or ""
    text = EMAIL_PATTERN.sub("[EMAIL]", text)
    text = PHONE_PATTERN.sub("[PHONE]", text)
    return EMPLOYEE_ID_PATTERN.sub("[EMP_ID]", text)


if __name__ == "__main__":
    sample = (
        "Password reset page broken (INC00072, since 2026-09-25 17:08). "
        "Please reach me at neha.j@example.com or +91-90000-00011, my employee ID is EMP-0192."
    )
    print("Before:", sample)
    print("After: ", mask(sample))

# Explicit credential assignments and common bearer tokens. Not a complete DLP system.
_SECRET_PATTERN = re.compile(r'(?i)\b(password|passwd|api[_ -]?key|access[_ -]?token|secret)\s*[:=]\s*[^\s,;]+')
_BEARER_PATTERN = re.compile(r'(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}')
_basic_mask = mask
def mask(text: str) -> str:
    text = _basic_mask(text)
    text = _SECRET_PATTERN.sub(lambda m: m.group(1)+'=[REDACTED]',text)
    return _BEARER_PATTERN.sub('Bearer [REDACTED]',text)
