"""Standalone live Vision LLM evaluation script (not run during pytest).

Usage:
    GROQ_API_KEY=... python engines/scripts/eval_vision.py \
        --images-dir /path/to/labels \
        --model qwen/qwen3.8-27b \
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
    DEFAULT_CLOUDFLARE_MODEL,
    DEFAULT_GROQ_BASE_URL,
    DEFAULT_GROQ_MODEL,
    derive_cloudflare_ai_base_url,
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
    model: str,
    expected_map: dict[str, dict[str, Any]],
    groq_api_key: Optional[str],
    base_url: str,
    cloudflare_account_id: Optional[str],
    cloudflare_api_token: Optional[str],
    cloudflare_model: str,
    timeout: float,
) -> int:
    images = sorted(
        p for p in images_dir.iterdir()
        if p.is_file() and p.suffix.lower() in _IMAGE_EXTS
    )
    if not images:
        print(f"No supported images found in {images_dir}")
        return 1

    totals = {field: [0, 0] for field in _CRITICAL_FIELDS}  # [correct, total]

    print(f"Evaluating {len(images)} image(s) with primary={model}, fallback={cloudflare_model}")
    for img_path in images:
        raw_bytes = img_path.read_bytes()
        t0 = time.perf_counter()
        outcome = await extract_label_with_vision_async(
            raw_bytes,
            groq_api_key=groq_api_key,
            groq_model=model,
            groq_base_url=base_url,
            cloudflare_account_id=cloudflare_account_id,
            cloudflare_api_token=cloudflare_api_token,
            cloudflare_model=cloudflare_model,
            cloudflare_base_url=derive_cloudflare_ai_base_url(cloudflare_account_id),
            primary_timeout=timeout,
            fallback_timeout=timeout,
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
    parser = argparse.ArgumentParser(description="Evaluate Vision LLM on label images")
    parser.add_argument("--images-dir", required=True, type=Path, help="Folder of label images")
    parser.add_argument(
        "--model",
        default=os.environ.get("GROQ_MODEL", DEFAULT_GROQ_MODEL),
        help="Groq primary model ID",
    )
    parser.add_argument(
        "--cloudflare-model",
        default=os.environ.get("CLOUDFLARE_MODEL", DEFAULT_CLOUDFLARE_MODEL),
        help="Cloudflare Workers AI fallback model ID",
    )
    parser.add_argument("--expected-json", type=Path, default=None, help="Optional expected values JSON")
    parser.add_argument("--timeout", type=float, default=25.0, help="Timeout per request (seconds)")
    parser.add_argument(
        "--base-url",
        default=os.environ.get("GROQ_BASE_URL", DEFAULT_GROQ_BASE_URL),
        help="Groq API base URL",
    )
    args = parser.parse_args()

    groq_api_key = os.environ.get("GROQ_API_KEY", "").strip() or None
    cf_account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip() or None
    cf_api_token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip() or None
    if not groq_api_key and not (cf_account_id and cf_api_token):
        print(
            "Error: Set GROQ_API_KEY or CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_API_TOKEN.",
            file=sys.stderr,
        )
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
            model=args.model,
            expected_map=expected_map,
            groq_api_key=groq_api_key,
            base_url=args.base_url,
            cloudflare_account_id=cf_account_id,
            cloudflare_api_token=cf_api_token,
            cloudflare_model=args.cloudflare_model,
            timeout=args.timeout,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
