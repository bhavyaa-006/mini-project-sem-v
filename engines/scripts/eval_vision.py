"""Standalone live Vision LLM evaluation script (not run during pytest).

Usage:
    GEMINI_API_KEY=... python engines/scripts/eval_vision.py \
        --images-dir /path/to/labels \
<<<<<<< HEAD
=======
        --model gemini-2.5-flash \
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
        --expected-json /path/to/expected.json
"""

import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any, Optional

_ENGINES_ROOT = Path(__file__).resolve().parents[1]
if str(_ENGINES_ROOT) not in sys.path:
    sys.path.insert(0, str(_ENGINES_ROOT))

from safescan_engines.ocr.vision import extract_label_with_vision_async  # noqa: E402
from safescan_engines.llm_client import (  # noqa: E402
<<<<<<< HEAD
    GEMINI_PRIMARY_MODEL,
=======
    DEFAULT_GEMINI_BASE_URL,
    DEFAULT_GEMINI_FALLBACK_MODEL,
    DEFAULT_GEMINI_PRIMARY_MODEL,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
)
from safescan_engines.schemas import ProductExtractionResult  # noqa: E402

_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
_CRITICAL_FIELDS = (
    "net_quantity",
    "mrp",
    "manufacture_date",
    "expiry_date",
    "fssai_license_number",
    "ingredients",
)


def _norm_text(val: Any) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip().casefold()


def _norm_mrp(val: Any) -> str:
    text = _norm_text(val)
    match = re.search(r"(\d+(?:\.\d{1,2})?)", text)
    if match:
        return f"{float(match.group(1)):.2f}"
    return text


def _compare_field(field: str, expected: Any, actual: Any) -> bool:
    if expected is None:
        return actual is None
    if actual is None:
        return False
    if field == "mrp":
        return _norm_mrp(expected) == _norm_mrp(actual)
    if field == "fssai_license_number":
        return re.sub(r"\D", "", str(expected)) == re.sub(r"\D", "", str(actual))
    if field == "ingredients":
        exp_list = (
            expected
            if isinstance(expected, list)
            else [x.strip() for x in str(expected).split(",") if x.strip()]
        )
        act_list = (
            actual
            if isinstance(actual, list)
            else [x.strip() for x in str(actual).split(",") if x.strip()]
        )
        exp_set = {re.sub(r"\s+", " ", x).strip().casefold() for x in exp_list if x}
        act_set = {re.sub(r"\s+", " ", x).strip().casefold() for x in act_list if x}
        if not exp_set:
            return not act_set
        overlap = len(exp_set & act_set) / len(exp_set)
        return overlap >= 0.8
    return _norm_text(expected) == _norm_text(actual)


def _extract_field_value(extraction: Optional[ProductExtractionResult], field: str) -> Any:
    if extraction is None:
        return None
    fobj = getattr(extraction, field, None)
    return fobj.value if fobj is not None else None


async def _evaluate_folder(
    *,
    images_dir: Path,
<<<<<<< HEAD
    expected_map: dict[str, dict[str, Any]],
    gemini_api_key: str,
=======
    model: str,
    fallback_model: str,
    expected_map: dict[str, dict[str, Any]],
    gemini_api_key: str,
    base_url: str,
    timeout: float,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
) -> int:
    images = sorted(
        p for p in images_dir.iterdir()
        if p.is_file() and p.suffix.lower() in _IMAGE_EXTS
    )
    if not images:
        print(f"No supported images found in {images_dir}")
        return 1

    totals = {field: [0, 0] for field in _CRITICAL_FIELDS}  # [correct, total]

<<<<<<< HEAD
    print(f"Evaluating {len(images)} image(s) with primary={GEMINI_PRIMARY_MODEL}")
=======
    print(f"Evaluating {len(images)} image(s) with primary={model}, fallback={fallback_model}")
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    for img_path in images:
        raw_bytes = img_path.read_bytes()
        t0 = time.perf_counter()
        outcome = await extract_label_with_vision_async(
            raw_bytes,
            gemini_api_key=gemini_api_key,
<<<<<<< HEAD
=======
            gemini_primary_model=model,
            gemini_fallback_model=fallback_model,
            gemini_base_url=base_url,
            primary_timeout=timeout,
            fallback_timeout=timeout,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
            use_cache=False,
        )
        elapsed = round(time.perf_counter() - t0, 2)
        print(f"\n=== {img_path.name} ({elapsed}s) ===")
        if outcome.retake_photo is not None:
            print(f"  RETAKE_PHOTO: {outcome.retake_photo}")
            continue
        if outcome.structured_extraction is None:
            print(f"  ERROR: {outcome.error}")
            continue

        ext = outcome.structured_extraction
        expected = expected_map.get(img_path.name) or expected_map.get(img_path.stem) or {}
        for field in _CRITICAL_FIELDS:
            fobj = getattr(ext, field)
            val = fobj.value
            conf = fobj.confidence
            status_tag = ""
            if field in expected:
                is_ok = _compare_field(field, expected[field], val)
                totals[field][1] += 1
                if is_ok:
                    totals[field][0] += 1
                status_tag = " [OK]" if is_ok else f" [MISMATCH expected={expected[field]!r}]"
            print(f"  {field}: {val!r} (conf={conf}){status_tag}")

    if expected_map:
        print("\n=== Summary Per-Field Accuracy ===")
        for field in _CRITICAL_FIELDS:
            ok_cnt, total_cnt = totals[field]
            if total_cnt > 0:
                pct = round((ok_cnt / total_cnt) * 100, 1)
                print(f"  {field}: {ok_cnt}/{total_cnt} ({pct}%)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate Gemini Vision LLM on label images")
    parser.add_argument("--images-dir", required=True, type=Path, help="Folder of label images")
<<<<<<< HEAD
    parser.add_argument("--expected-json", type=Path, default=None, help="Optional expected values JSON")
=======
    parser.add_argument(
        "--model",
        default=os.environ.get("GEMINI_PRIMARY_MODEL", DEFAULT_GEMINI_PRIMARY_MODEL),
        help="Gemini primary model ID",
    )
    parser.add_argument(
        "--fallback-model",
        default=os.environ.get("GEMINI_FALLBACK_MODEL", DEFAULT_GEMINI_FALLBACK_MODEL),
        help="Gemini fallback model ID",
    )
    parser.add_argument("--expected-json", type=Path, default=None, help="Optional expected values JSON")
    parser.add_argument("--timeout", type=float, default=12.0, help="Timeout per request (seconds)")
    parser.add_argument(
        "--base-url",
        default=os.environ.get("GEMINI_BASE_URL", DEFAULT_GEMINI_BASE_URL),
        help="Gemini OpenAI-compatible API base URL",
    )
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
    args = parser.parse_args()

    gemini_api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not gemini_api_key:
        print("Error: Set GEMINI_API_KEY.", file=sys.stderr)
        return 2
    if not args.images_dir.is_dir():
        print(f"Error: images directory does not exist: {args.images_dir}", file=sys.stderr)
        return 2

    expected_map: dict[str, dict[str, Any]] = {}
    if args.expected_json is not None:
        expected_map = json.loads(args.expected_json.read_text(encoding="utf-8"))

    return asyncio.run(
        _evaluate_folder(
            images_dir=args.images_dir,
<<<<<<< HEAD
            expected_map=expected_map,
            gemini_api_key=gemini_api_key,
=======
            model=args.model,
            fallback_model=args.fallback_model,
            expected_map=expected_map,
            gemini_api_key=gemini_api_key,
            base_url=args.base_url,
            timeout=args.timeout,
>>>>>>> 4c10ce83ecefcb1115d5a1508752d489ddeae7b9
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
