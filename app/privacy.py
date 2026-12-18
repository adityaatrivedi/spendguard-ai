"""Pre-LLM PII redaction module using deterministic Indian regexes and contextual NER."""

from dataclasses import dataclass, field
import os
import re
from typing import Any, Iterable


# Valid 15-character Indian GSTIN format: 2 digits + 10-char PAN + entity + Z + check digit
GSTIN_PATTERN = re.compile(r"\b[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")

# Credit/Debit card patterns: full 13-19 digits or masked card numbers (XXXX-XXXX-XXXX-1234)
MASKED_CARD_PATTERN = re.compile(
    r"(?i)(?:\b(?:card|visa|mastercard|rupay|amex)\s*(?:no\.?|number|#|:)?\s*)?"
    r"(?:\b(?:[Xx*]{4}[-\s]?){2,3}[0-9]{4}\b|\b[0-9]{4}[-\s]?(?:[Xx*]{4}[-\s]?){2}[0-9]{4}\b)"
)
RAW_CARD_PATTERN = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")

# Indian Aadhaar: 12 digits starting with 2-9 (spaces/hyphens optional) or labeled masked Aadhaar
AADHAAR_PATTERN = re.compile(r"(?<!\d)[2-9][0-9]{3}[\s-]?[0-9]{4}[\s-]?[0-9]{4}(?!\d)")
LABELED_AADHAAR_MASKED = re.compile(
    r"(?i)(?:aadhaar|uidai|uid)\s*(?:no\.?|number|#|:)?\s*[Xx*]{4}[\s-]?[Xx*]{4}[\s-]?[0-9]{4}"
)

# Indian PAN: 10 alphanumeric characters (must NOT overlap GSTIN spans)
PAN_PATTERN = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")

# Indian personal phone numbers (+91 / 0 / 10-digit mobile starting 6-9)
PHONE_PATTERN = re.compile(
    r"(?<!\d)(?:\+91[\s-]?|91[\s-]?|0)?[6-9][0-9]{4}[\s-]?[0-9]{5}(?!\d)"
)

# Personal email addresses
EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

# Labeled personal name field (keeps merchant names and line items untouched)
LABELED_NAME_PATTERN = re.compile(
    r"(?im)^((?:cardholder|employee\s*name|guest\s*name|passenger\s*name|customer\s*name)\s*[:\-]\s*)([A-Za-z][A-Za-z.\s]{1,50})$"
)

_NLP: Any = False  # Lazy-loaded sentinel; False means uninitialized


def _get_nlp() -> Any:
    """Lazy-load spaCy model unless SPENDGUARD_ENABLE_SPACY=false (saves ~200 MB RAM on 512 MB hosts)."""
    global _NLP
    if _NLP is not False:
        return _NLP
    if os.environ.get("SPENDGUARD_ENABLE_SPACY", "true").lower() in ("0", "false", "no"):
        _NLP = None
        return None
    try:
        import spacy

        _NLP = spacy.load("en_core_web_sm")
    except Exception:
        _NLP = None
    return _NLP


@dataclass
class RedactionResult:
    """Result of pre-LLM PII sanitization."""

    masked_text: str
    pii_redacted_fields: list[str] = field(default_factory=list)
    pii_counts: dict[str, int] = field(default_factory=dict)


def _luhn_valid(digits: str) -> bool:
    """Validate 13-19 digit sequence with Luhn algorithm to avoid false positives."""
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    if len(set(digits)) == 1:
        return False
    total = 0
    reverse_digits = digits[::-1]
    for idx, ch in enumerate(reverse_digits):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _overlaps(span: tuple[int, int], protected_spans: Iterable[tuple[int, int]]) -> bool:
    start, end = span
    return any(not (end <= p_start or start >= p_end) for p_start, p_end in protected_spans)


def _apply_replacements(
    text: str,
    replacements: list[tuple[int, int, str, str]],
) -> tuple[str, dict[str, int]]:
    """Apply non-overlapping span replacements from right to left."""
    sorted_reps = sorted(replacements, key=lambda x: (x[0], -(x[1] - x[0])))
    accepted: list[tuple[int, int, str, str]] = []
    last_end = -1
    for start, end, token, label in sorted_reps:
        if start < last_end:
            continue
        accepted.append((start, end, token, label))
        last_end = end

    counts: dict[str, int] = {}
    out = text
    for start, end, token, label in reversed(accepted):
        out = out[:start] + token + out[end:]
        counts[label] = counts.get(label, 0) + 1
    return out, counts


def redact_pii(text: str) -> RedactionResult:
    """
    Mask sensitive PII (card numbers, PAN, Aadhaar, personal phones, emails, cardholder names)
    before external LLM inference while preserving Merchant Name, GSTIN, dates, and line items.
    """
    if not text:
        return RedactionResult(masked_text="", pii_redacted_fields=[], pii_counts={})

    # Protect valid 15-char GSTINs so inner 10 chars are never mistaken for standalone PANs
    gstin_spans = [(m.start(), m.end()) for m in GSTIN_PATTERN.finditer(text)]
    occupied: list[tuple[int, int]] = list(gstin_spans)
    replacements: list[tuple[int, int, str, str]] = []

    def add_match(start: int, end: int, token: str, field_name: str) -> None:
        if _overlaps((start, end), occupied):
            return
        occupied.append((start, end))
        replacements.append((start, end, token, field_name))

    # 1. Masked and raw credit/debit cards
    for m in MASKED_CARD_PATTERN.finditer(text):
        add_match(m.start(), m.end(), "[CARD_REDACTED]", "CARD_NUMBER")

    for m in RAW_CARD_PATTERN.finditer(text):
        span = (m.start(), m.end())
        if _overlaps(span, occupied):
            continue
        digits = re.sub(r"\D", "", m.group(0))
        ctx_window = text[max(0, m.start() - 25) : m.start()].lower()
        if any(kw in ctx_window for kw in ("fssai", "license", "lic.", "order id", "utr")):
            continue
        has_card_ctx = any(
            kw in ctx_window for kw in ("card", "visa", "master", "rupay", "amex", "debit", "credit")
        )
        if _luhn_valid(digits) or (has_card_ctx and 13 <= len(digits) <= 19):
            add_match(m.start(), m.end(), "[CARD_REDACTED]", "CARD_NUMBER")

    # 2. Aadhaar numbers (12 digits or labeled masked Aadhaar)
    for m in LABELED_AADHAAR_MASKED.finditer(text):
        add_match(m.start(), m.end(), "[AADHAAR_REDACTED]", "AADHAAR")

    for m in AADHAAR_PATTERN.finditer(text):
        span = (m.start(), m.end())
        if _overlaps(span, occupied):
            continue
        raw_val = m.group(0)
        digits = re.sub(r"\D", "", raw_val)
        ctx_window = text[max(0, m.start() - 30) : m.start()].lower()
        # Avoid redacting plain 12-digit invoice numbers unless spaced/hyphenated or labeled Aadhaar
        is_grouped = bool(re.search(r"[\s-]", raw_val))
        has_aadhaar_ctx = any(kw in ctx_window for kw in ("aadhaar", "aadhar", "uid", "uidai"))
        if len(digits) == 12 and (is_grouped or has_aadhaar_ctx):
            add_match(m.start(), m.end(), "[AADHAAR_REDACTED]", "AADHAAR")

    # 3. Standalone Indian PAN (protected from overlapping GSTINs)
    for m in PAN_PATTERN.finditer(text):
        add_match(m.start(), m.end(), "[PAN_REDACTED]", "PAN")

    # 4. Personal phone numbers
    for m in PHONE_PATTERN.finditer(text):
        span = (m.start(), m.end())
        if _overlaps(span, occupied):
            continue
        raw_val = m.group(0)
        if raw_val.startswith("1800"):
            continue
        ctx_window = text[max(0, m.start() - 28) : m.start()].lower()
        if any(kw in ctx_window for kw in ("inv", "invoice", "bill no", "txn", "utr", "ref", "order", "hsn", "sac", "fssai")):
            continue
        add_match(m.start(), m.end(), "[PHONE_REDACTED]", "PHONE_NUMBER")

    # 5. Personal email addresses
    for m in EMAIL_PATTERN.finditer(text):
        add_match(m.start(), m.end(), "[EMAIL_REDACTED]", "EMAIL")

    # 6. Contextual NER / labeled personal name (never touch restaurant names or menu items)
    for m in LABELED_NAME_PATTERN.finditer(text):
        name_start, name_end = m.start(2), m.end(2)
        candidate_name = m.group(2).strip()
        if _overlaps((name_start, name_end), occupied):
            continue
        should_redact = True
        nlp = _get_nlp()
        if nlp is not None and len(candidate_name.split()) >= 2:
            doc = nlp(candidate_name)
            # Redact if NER recognizes PERSON or it's an explicit personal label
            should_redact = any(ent.label_ == "PERSON" for ent in doc.ents) or True
        if should_redact and candidate_name:
            add_match(name_start, name_end, "[NAME_REDACTED]", "PERSON_NAME")

    masked_text, counts = _apply_replacements(text, replacements)
    ordered_fields = sorted(counts.keys())
    return RedactionResult(
        masked_text=masked_text,
        pii_redacted_fields=ordered_fields,
        pii_counts=counts,
    )
