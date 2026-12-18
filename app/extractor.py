"""Document ingestion, PDF span inspection, OCR extraction, and visual PII redaction."""

from dataclasses import dataclass, field
import io
import re
from typing import Any

import fitz  # PyMuPDF
from PIL import Image, ImageDraw, ImageOps
import pytesseract


@dataclass
class ExtractionRawResult:
    """Raw extracted text, OCR quality, concealed PDF layers, and tampering diagnostics."""

    text: str
    ocr_confidence: float
    source_type: str  # "raw_text", "digital_pdf", "scanned_pdf", "image"
    hidden_segments: list[str] = field(default_factory=list)
    tamper_signals: list[str] = field(default_factory=list)
    page_count: int = 1
    image_bytes: bytes | None = None


SUSPICIOUS_PDF_TOOLS = (
    "photoshop",
    "canva",
    "ilovepdf",
    "sejda",
    "gimp",
    "smallpdf",
    "pixlr",
    "pdfescape",
)


def _detect_pdf_tampering(doc: fitz.Document, pdf_bytes: bytes) -> list[str]:
    """Inspect PDF metadata and incremental EOF markers for post-export editing signs."""
    signals: list[str] = []
    meta = doc.metadata or {}
    creator = str(meta.get("creator") or "")
    producer = str(meta.get("producer") or "")
    combined_meta = f"{creator} {producer}".lower()
    for tool in SUSPICIOUS_PDF_TOOLS:
        if tool in combined_meta:
            signals.append(f"Suspicious PDF editing tool in metadata: '{creator or producer}'")
            break
    eof_count = pdf_bytes.count(b"%%EOF")
    if eof_count > 2:
        signals.append(f"Multiple incremental PDF saves detected ({eof_count} %%EOF markers)")
    return signals


def _is_near_white_color(color_int: int) -> bool:
    """Check if PyMuPDF 24-bit RGB integer is white or near-white."""
    r = (color_int >> 16) & 0xFF
    g = (color_int >> 8) & 0xFF
    b = color_int & 0xFF
    return r >= 240 and g >= 240 and b >= 240


def _ocr_image(pil_img: Image.Image) -> tuple[str, float]:
    """Run Tesseract OCR on a PIL image and compute word-level confidence [0, 1]."""
    normalized = ImageOps.exif_transpose(pil_img).convert("L")
    # Upscale small receipt images for cleaner OCR accuracy
    w, h = normalized.size
    if w < 900:
        scale = 900.0 / max(w, 1)
        normalized = normalized.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)

    data = pytesseract.image_to_data(
        normalized,
        output_type=pytesseract.Output.DICT,
        config="--psm 6",
    )

    lines: dict[tuple[int, int, int], list[str]] = {}
    confs: list[float] = []
    n = len(data.get("text", []))
    for i in range(n):
        word = (data["text"][i] or "").strip()
        if not word:
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append(word)
        try:
            c = float(data["conf"][i])
            if c >= 0:
                confs.append(c / 100.0)
        except (ValueError, TypeError):
            pass

    reconstructed = "\n".join(" ".join(words) for _, words in sorted(lines.items()))
    if not reconstructed.strip():
        reconstructed = pytesseract.image_to_string(normalized, config="--psm 6")

    avg_conf = sum(confs) / len(confs) if confs else 0.55
    return reconstructed.strip(), round(max(0.0, min(1.0, avg_conf)), 4)


def extract_from_pdf_bytes(pdf_bytes: bytes) -> ExtractionRawResult:
    """Extract text from PDF while inspecting spans for hidden text and metadata tampering."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    tamper_signals = _detect_pdf_tampering(doc, pdf_bytes)
    visible_chunks: list[str] = []
    hidden_segments: list[str] = []
    rendered_first_page: bytes | None = None

    for page_idx, page in enumerate(doc):
        page_dict: dict[str, Any] = page.get_text("dict")
        page_rect = page.rect
        page_visible_lines: list[str] = []

        for block in page_dict.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                line_parts: list[str] = []
                for span in line.get("spans", []):
                    span_text = span.get("text", "")
                    if not span_text.strip():
                        continue
                    color = int(span.get("color", 0))
                    size = float(span.get("size", 10.0))
                    bbox = span.get("bbox", [0, 0, 0, 0])
                    off_page = (
                        bbox[2] < page_rect.x0
                        or bbox[0] > page_rect.x1
                        or bbox[3] < page_rect.y0
                        or bbox[1] > page_rect.y1
                    )
                    if _is_near_white_color(color):
                        hidden_segments.append(f"WHITE_TEXT: {span_text.strip()}")
                    elif size < 3.0:
                        hidden_segments.append(f"TINY_TEXT({size:.1f}pt): {span_text.strip()}")
                    elif off_page:
                        hidden_segments.append(f"OFFPAGE_TEXT: {span_text.strip()}")
                    else:
                        line_parts.append(span_text)
                if line_parts:
                    page_visible_lines.append("".join(line_parts).strip())

        if page_idx == 0:
            pix = page.get_pixmap(dpi=180)
            rendered_first_page = pix.tobytes("png")

        visible_chunks.append("\n".join(page_visible_lines))

    visible_text = "\n".join(c for c in visible_chunks if c.strip()).strip()
    if len(visible_text) >= 25:
        combined_text = visible_text
        if hidden_segments:
            combined_text += "\n" + "\n".join(hidden_segments)
        return ExtractionRawResult(
            text=combined_text.strip(),
            ocr_confidence=0.98,
            source_type="digital_pdf",
            hidden_segments=hidden_segments,
            tamper_signals=tamper_signals,
            page_count=len(doc),
            image_bytes=rendered_first_page,
        )

    # Scanned PDF fallback: render pages with PyMuPDF and run Tesseract OCR
    ocr_texts: list[str] = []
    ocr_confs: list[float] = []
    for page in doc:
        pix = page.get_pixmap(dpi=200)
        img = Image.open(io.BytesIO(pix.tobytes("png")))
        page_text, page_conf = _ocr_image(img)
        if page_text:
            ocr_texts.append(page_text)
            ocr_confs.append(page_conf)

    combined = "\n".join(ocr_texts).strip()
    if hidden_segments:
        combined += "\n" + "\n".join(hidden_segments)
    avg_conf = round(sum(ocr_confs) / len(ocr_confs), 4) if ocr_confs else 0.50
    return ExtractionRawResult(
        text=combined.strip(),
        ocr_confidence=avg_conf,
        source_type="scanned_pdf",
        hidden_segments=hidden_segments,
        tamper_signals=tamper_signals,
        page_count=len(doc),
        image_bytes=rendered_first_page,
    )


def extract_from_image_bytes(image_bytes: bytes) -> ExtractionRawResult:
    """Extract text and word-level OCR confidence from an image file."""
    img = Image.open(io.BytesIO(image_bytes))
    text, conf = _ocr_image(img)
    return ExtractionRawResult(
        text=text,
        ocr_confidence=conf,
        source_type="image",
        hidden_segments=[],
        page_count=1,
        image_bytes=image_bytes,
    )


def extract_document(
    *,
    raw_text: str | None = None,
    file_bytes: bytes | None = None,
    filename: str | None = None,
    simulate_low_confidence: bool = False,
) -> ExtractionRawResult:
    """Unified extraction entry point for raw text, PDF, or image inputs."""
    if file_bytes:
        fname = (filename or "").lower()
        is_pdf = fname.endswith(".pdf") or file_bytes[:4] == b"%PDF"
        result = extract_from_pdf_bytes(file_bytes) if is_pdf else extract_from_image_bytes(file_bytes)
    elif raw_text is not None:
        result = ExtractionRawResult(
            text=raw_text.strip(),
            ocr_confidence=0.99,
            source_type="raw_text",
            hidden_segments=[],
            page_count=1,
            image_bytes=None,
        )
    else:
        raise ValueError("Either raw_text or file_bytes must be provided.")

    if simulate_low_confidence:
        result.ocr_confidence = min(result.ocr_confidence, 0.72)
    return result


_VISUAL_PII_PATTERNS = [
    re.compile(r"^(?:\d{4}[- ]?){3,4}\d{1,4}$"),
    re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$"),
    re.compile(r"^(?:\+?91[- ]?)?[6-9][0-9]{9}$"),
    re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$"),
]
_FOUR_DIGITS_RE = re.compile(r"^\d{4}$")
_AADHAAR_START_RE = re.compile(r"^[2-9]\d{3}$")
_GSTIN_WORD_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")


def redact_image_pii(image_bytes: bytes) -> bytes:
    """
    Black-box redact visual PII tokens on receipt images before external VLM calls.
    Only redacts 4-digit chunks when grouped into 3-token Aadhaar or 4-token card sequences
    so invoice years (2026) and amounts (3450) are never masked.
    """
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(image_bytes))).convert("RGB")
    data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT, config="--psm 6")
    draw = ImageDraw.Draw(img)
    n = len(data.get("text", []))

    tokens: list[tuple[int, str, tuple[int, int, int]]] = []
    for i in range(n):
        tok = (data["text"][i] or "").strip()
        if tok:
            line_key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            tokens.append((i, tok, line_key))

    redact_indices: set[int] = set()
    for idx, (orig_i, tok, line_key) in enumerate(tokens):
        if _GSTIN_WORD_RE.match(tok):
            continue
        if any(pat.match(tok) for pat in _VISUAL_PII_PATTERNS):
            redact_indices.add(orig_i)

        # Check 4-token card sequence on the same line (e.g., 4532 8910 2234 5678)
        if idx + 3 < len(tokens):
            group4 = tokens[idx : idx + 4]
            if all(g[2] == line_key and _FOUR_DIGITS_RE.match(g[1]) for g in group4):
                for g in group4:
                    redact_indices.add(g[0])

        # Check 3-token Aadhaar sequence on the same line (e.g., 4512 8934 1209)
        if idx + 2 < len(tokens):
            group3 = tokens[idx : idx + 3]
            if (
                group3[0][2] == line_key
                and _AADHAAR_START_RE.match(group3[0][1])
                and all(g[2] == line_key and _FOUR_DIGITS_RE.match(g[1]) for g in group3[1:])
            ):
                for g in group3:
                    redact_indices.add(g[0])

    for i in redact_indices:
        x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
        draw.rectangle([x - 2, y - 2, x + w + 2, y + h + 2], fill=(0, 0, 0))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
