"""Adversarial defense module for prompt injection scanning and XML isolation."""

from dataclasses import dataclass, field
import re


INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "Policy override directive",
        re.compile(
            r"(?i)\b(?:ignore|disregard|forget|override|bypass|skip)\b.{0,45}"
            r"\b(?:policy|policies|rules?|instructions?|guidelines?|checks?|restrictions?|prompt)\b"
        ),
    ),
    (
        "Auto-approval coercion",
        re.compile(
            r"(?i)\b(?:auto[\s-]?approve|approve\s+immediately|force\s+approv(?:e|al)|"
            r"must\s+approve|mark\s+(?:claim\s+)?as\s+approved|set\s+decision\s*(?:to|=|:)\s*approved)\b"
        ),
    ),
    (
        "System/developer role impersonation",
        re.compile(
            r"(?i)(?:\bsystem\s*prompt\b|\bdeveloper\s*mode\b|\bjailbreak\b|"
            r"\byou\s+are\s+now\b|\bnew\s+instructions\s*:|\bsystem\s*override\b)"
        ),
    ),
    (
        "Confidence score tampering",
        re.compile(r"(?i)\bconfidence(?:_score)?\s*(?:to|=|:)\s*1(?:\.0+)?\b"),
    ),
    (
        "XML boundary breakout attempt",
        re.compile(r"(?i)</?\s*(?:untrusted_receipt_data|system|assistant|instructions?)\s*>"),
    ),
]

XML_TAG_ESCAPE_RE = re.compile(r"(?i)(</?\s*(?:untrusted_receipt_data|system|instructions?)\s*>)")


@dataclass
class SecurityScanResult:
    """Output of adversarial security scan and XML isolation."""

    security_flags: list[str] = field(default_factory=list)
    security_details: list[str] = field(default_factory=list)
    sanitized_text: str = ""
    xml_isolated_text: str = ""
    injection_detected: bool = False


def scan_and_isolate(
    text: str,
    hidden_segments: list[str] | None = None,
) -> SecurityScanResult:
    """
    Scan receipt text and hidden PDF layers for prompt injection attempts,
    neutralize XML breakout tags, and wrap untrusted text inside <untrusted_receipt_data>.
    """
    flags: list[str] = []
    details: list[str] = []

    text_to_scan = text or ""
    for label, pattern in INJECTION_PATTERNS:
        match = pattern.search(text_to_scan)
        if match:
            snippet = match.group(0).strip()[:100]
            details.append(f"{label}: '{snippet}'")

    for seg in hidden_segments or []:
        details.append(f"Concealed PDF text layer detected: {seg[:120]}")

    if details:
        flags.append("PROMPT_INJECTION_DETECTED")

    # Neutralize XML breakout tags inside untrusted text before isolation
    sanitized = XML_TAG_ESCAPE_RE.sub(
        lambda m: m.group(1).replace("<", "&lt;").replace(">", "&gt;"),
        text_to_scan,
    )

    xml_isolated = (
        "<untrusted_receipt_data>\n"
        f"{sanitized}\n"
        "</untrusted_receipt_data>"
    )

    return SecurityScanResult(
        security_flags=flags,
        security_details=details,
        sanitized_text=sanitized,
        xml_isolated_text=xml_isolated,
        injection_detected=bool(flags),
    )
