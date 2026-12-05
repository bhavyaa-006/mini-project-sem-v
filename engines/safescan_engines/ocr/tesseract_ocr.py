import logging
import os
import re
import time

os.environ.setdefault("OMP_THREAD_LIMIT", "1")

import cv2
import numpy as np
from PIL import Image, ImageOps

from safescan_engines.ocr import OcrDocumentResult, OcrLine
from safescan_engines.ocr.preprocess import (
    load_pil_image,
    preprocess_inkjet,
)

logger = logging.getLogger(__name__)

_TESSERACT_TIMEOUT_SECONDS = 6
_OCR_SECOND_PASS_BUDGET_SECONDS = 10.0
_OCR_RESCUE_BUDGET_SECONDS = 12.0

try:
    import pytesseract
except ImportError as exc:
    raise ImportError(
        "pytesseract is required for Tesseract OCR. Install with pip install -e '.[ocr]'"
    ) from exc


def run_tesseract_ocr(
    image: np.ndarray,
    preprocessed: bool = False,
    psm: int = 6,
) -> OcrDocumentResult:
    data = pytesseract.image_to_data(
        image,
        config=f"--oem 3 --psm {psm}",
        output_type=pytesseract.Output.DICT,
        timeout=_TESSERACT_TIMEOUT_SECONDS,
    )
    groups: dict[tuple[int, int, int], list[dict[str, object]]] = {}
    count = len(data.get("text", []))
    for index in range(count):
        text = str(data["text"][index]).strip()
        try:
            conf = float(data["conf"][index])
        except (TypeError, ValueError):
            conf = -1.0
        if not text or conf < 0:
            continue
        key = (
            int(data["block_num"][index]),
            int(data["par_num"][index]),
            int(data["line_num"][index]),
        )
        groups.setdefault(key, []).append({
            "text": text,
            "conf": conf,
            "left": int(data["left"][index]),
            "top": int(data["top"][index]),
            "width": int(data["width"][index]),
            "height": int(data["height"][index]),
        })

    lines: list[OcrLine] = []
    for key in sorted(groups):
        words = sorted(groups[key], key=lambda word: word["left"])
        text = " ".join(str(word["text"]) for word in words)
        left = min(int(word["left"]) for word in words)
        top = min(int(word["top"]) for word in words)
        right = max(int(word["left"]) + int(word["width"]) for word in words)
        bottom = max(int(word["top"]) + int(word["height"]) for word in words)
        confidence = sum(float(word["conf"]) for word in words) / len(words) / 100.0
        lines.append(OcrLine(
            text=text,
            confidence=max(0.0, min(1.0, confidence)),
            bbox=[
                (float(left), float(top)),
                (float(right), float(top)),
                (float(right), float(bottom)),
                (float(left), float(bottom)),
            ],
        ))
    mean = sum(line.confidence for line in lines) / len(lines) if lines else 0.0
    return OcrDocumentResult(
        engine="tesseract",
        preprocessed=preprocessed,
        full_text="\n".join(line.text for line in lines),
        lines=lines,
        mean_confidence=max(0.0, min(1.0, mean)),
    )


_FIELD_CUES = (
    re.compile(r"\bM\.?\s*R\.?\s*P\b|\bMAX\s+RETAIL\s+PRICE\b", re.I),
    re.compile(r"\b(?:PKD|MFD|MFG|PACKED)\b", re.I),
    re.compile(r"\b(?:EXP|USE\s+BY|BEST\s+BEFORE|BB)\b", re.I),
    re.compile(r"\b(?:BATCH|B\.?\s*NO|LOT|L\.?\s*NO)\b", re.I),
)


def _cue_count(text: str) -> int:
    return sum(bool(pattern.search(text)) for pattern in _FIELD_CUES)


def _deduplicate_lines(lines: list[OcrLine]) -> list[OcrLine]:
    unique: dict[str, OcrLine] = {}
    for line in lines:
        normalized = re.sub(r"\s+", " ", line.text).strip()
        if not normalized:
            continue
        key = normalized.casefold()
        current = unique.get(key)
        if current is None or line.confidence > current.confidence:
            unique[key] = line.model_copy(update={"text": normalized})
    return list(unique.values())


def normalize_ocr_transcript(text: str) -> str:
    normalized = text
    # Fix ₹ misread as 'F ' or '2 ' immediately before price decimals near MRP (same or next line).
    mrp_prefix = re.compile(
        r"(\b(?:M\.?\s*R\.?\s*P\.?|MAX(?:IMUM)?\s*RETAIL\s*PRICE)\b"
        r"(?:[^\n]{0,40}|\s*\n\s*))"
        r"(?<![A-Z0-9])[Ff2]\s+"
        r"(?=\d{1,5}(?:[.,]\d{1,2})?(?:\s*/-)?\b)",
        re.I,
    )
    normalized = mrp_prefix.sub(r"\1Rs. ", normalized)

    confusions = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1"})

    def correct_date(match: re.Match[str]) -> str:
        return match.group(1).translate(confusions)

    # 3-part numeric dates (DD/MM/YY, DD.MM.YYYY, etc.) and 2-part (MM/YYYY, MM.YY)
    normalized = re.sub(
        r"(?<![A-Z0-9])([0-9OIl]{1,2}[./-][0-9OIl]{1,2}[./-][0-9OIl]{2,4})"
        r"(?![A-Z0-9])",
        correct_date,
        normalized,
        flags=re.I,
    )
    normalized = re.sub(
        r"(?<![A-Z0-9])([0-9OIl]{1,2}[./-][0-9OIl]{4})(?![A-Z0-9])",
        correct_date,
        normalized,
        flags=re.I,
    )
    # Named-month dates like '12 MAR 2O26' or 'O5 JAN 26'
    normalized = re.sub(
        r"(?<![A-Z0-9])([0-9OIl]{1,2})([\s\-]+(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|SEPT|OCT|NOV|DEC)[A-Z]*[\s\-]+)([0-9OIl]{2,4})(?![A-Z0-9])",
        lambda m: f"{m.group(1).translate(confusions)}{m.group(2)}{m.group(3).translate(confusions)}",
        normalized,
        flags=re.I,
    )

    def correct_digits(match: re.Match[str]) -> str:
        candidate = match.group(0)
        corrected = candidate.translate(confusions)
        return corrected if corrected.isdigit() else candidate

    normalized = re.sub(r"\b[0-9OIl]{6}\b", correct_digits, normalized)

    def correct_license(match: re.Match[str]) -> str:
        digits = re.sub(r"\s+", "", match.group(1).translate(confusions))
        return digits if len(digits) == 14 and digits[0] in "12" else match.group(1)

    normalized = re.sub(
        r"(?<![A-Z0-9])([12Il][0-9OIl](?:[ \t]*[0-9OIl]){12})(?![ \t]*\d)",
        correct_license,
        normalized,
        flags=re.I,
    )
    return normalized


def _alnum_count(text: str) -> int:
    return sum(ch.isalnum() for ch in text)


def _lines_from_text(text: str, confidence: float = 0.85) -> list[OcrLine]:
    return [
        OcrLine(text=line.strip(), confidence=confidence, bbox=[])
        for line in text.splitlines()
        if line.strip()
    ]


def _run_grayscale_string_ocr(
    gray_pil: Image.Image,
    *,
    psm: int = 6,
) -> OcrDocumentResult:
    raw_text = pytesseract.image_to_string(
        gray_pil,
        config=f"--oem 3 --psm {psm}",
        timeout=_TESSERACT_TIMEOUT_SECONDS,
    )
    lines = _lines_from_text(raw_text)
    return OcrDocumentResult(
        engine="tesseract",
        preprocessed=True,
        full_text="\n".join(line.text for line in lines),
        lines=lines,
        mean_confidence=0.85 if lines else 0.0,
    )


def _safe_ocr_pass(label: str, fn) -> OcrDocumentResult | None:
    try:
        return fn()
    except pytesseract.TesseractNotFoundError:
        raise
    except (RuntimeError, pytesseract.TesseractError, OSError) as exc:
        logger.warning("Tesseract %s pass failed/timed out: %s", label, exc)
        return None


def run_tesseract_ensemble(
    image_source: str | bytes | np.ndarray,
) -> OcrDocumentResult:
    ocr_start = time.perf_counter()
    pil_rgb = load_pil_image(image_source)
    clean_gray = ImageOps.autocontrast(ImageOps.grayscale(pil_rgb), cutoff=1)

    documents: list[OcrDocumentResult] = []
    pass1 = _safe_ocr_pass(
        "grayscale-psm6", lambda: _run_grayscale_string_ocr(clean_gray, psm=6)
    )
    if pass1 is not None:
        documents.append(pass1)

    # Pass 2: adaptive threshold (--psm 11) unless Pass 1 already consumed the CPU budget.
    if time.perf_counter() - ocr_start < _OCR_SECOND_PASS_BUDGET_SECONDS:
        bgr_image = cv2.cvtColor(np.asarray(pil_rgb), cv2.COLOR_RGB2BGR)
        inkjet = preprocess_inkjet(bgr_image)
        pass2 = _safe_ocr_pass(
            "inkjet-psm11", lambda: run_tesseract_ocr(inkjet, preprocessed=True, psm=11)
        )
        if pass2 is not None:
            documents.append(pass2)

    first_pass_text = "\n".join(
        document.full_text for document in documents if document.full_text
    )

    # Single 90-degree orientation rescue only if combined alphanumeric output < 20 chars
    # and sufficient OCR budget remains.
    if (
        _alnum_count(first_pass_text) < 20
        and time.perf_counter() - ocr_start < _OCR_RESCUE_BUDGET_SECONDS
    ):
        rotated_gray = clean_gray.transpose(Image.Transpose.ROTATE_90)
        pass3 = _safe_ocr_pass(
            "rotate90-psm6", lambda: _run_grayscale_string_ocr(rotated_gray, psm=6)
        )
        if pass3 is not None:
            documents.append(pass3)

    normalized_lines = [
        line.model_copy(update={"text": normalize_ocr_transcript(line.text)})
        for document in documents
        for line in document.lines
    ]
    lines = _deduplicate_lines(normalized_lines)
    full_text = normalize_ocr_transcript(
        "\n".join(line.text for line in lines)
    )
    confidences = [line.confidence for line in lines]
    mean = sum(confidences) / len(confidences) if confidences else 0.0
    return OcrDocumentResult(
        engine="tesseract",
        preprocessed=True,
        full_text=full_text,
        lines=lines,
        mean_confidence=mean,
    )