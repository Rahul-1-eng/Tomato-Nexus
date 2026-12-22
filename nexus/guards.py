"""Redact text before it reaches any upstream or trace. Never log prompts."""
import re
import unicodedata

PATTERNS = (
    (re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b"), "[EMAIL]"),
    (re.compile(r"(?i)\b[A-Z]{5}[0-9]{4}[A-Z]\b"), "[PAN]"),
    # Match formatted Aadhaar before phone patterns so digits cannot be split.
    (re.compile(r"(?<!\d)[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?!\d)"), "[AADHAAR]"),
    (re.compile(r"(?<!\d)(?:\+?91[ -]?)?[6-9]\d{4}[ -]?\d{5}(?!\d)"), "[PHONE]"),
    # Devanagari digits are normalized below. This covers Hindi numerals as well.
)

def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return "".join(str(unicodedata.decimal(ch)) if unicodedata.category(ch) == "Nd" else ch for ch in text)

def redact(text: str) -> str:
    result = normalize(text)
    for pattern, placeholder in PATTERNS:
        result = pattern.sub(placeholder, result)
    return result

def protect(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [protect(v) for v in value]
    if isinstance(value, dict):
        return {k: protect(v) for k, v in value.items()}
    return value

def contains_blocked(value, topics):
    if isinstance(value, str):
        normalized = normalize(value).casefold()
        return any(normalize(topic).casefold() in normalized for topic in topics)
    if isinstance(value, list):
        return any(contains_blocked(v, topics) for v in value)
    if isinstance(value, dict):
        return any(contains_blocked(v, topics) for v in value.values())
    return False
