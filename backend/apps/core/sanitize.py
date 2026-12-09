"""Plain-text input hygiene.

Content is stored as plain text and always escaped on output (React / Django templates),
so we do not mangle legitimate characters such as '<' in maths questions. Here we only
normalise, strip control characters, and reject obviously dangerous markup (defence in depth).
"""
import re
import unicodedata

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_DANGEROUS = re.compile(r"<\s*/?\s*(script|iframe|object|embed|style|link|meta|svg)\b", re.I)


def clean_text(value) -> str:
    """Return cleaned text or raise ValueError if it contains disallowed markup."""
    value = unicodedata.normalize("NFC", "" if value is None else str(value))
    value = _CONTROL.sub("", value).strip()
    if _DANGEROUS.search(value):
        raise ValueError("HTML or script content is not allowed.")
    return value
