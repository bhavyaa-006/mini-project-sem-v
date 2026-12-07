"""Persistence orchestration for product analysis and scan results."""
from collections.abc import Mapping
import json
import time
from typing import Any, Optional

from sqlalchemy.orm import Session

from safescan_engines.data_sources.normalizer import (
    merge_product_records,
    normalize_nutrition_units,
    normalize_product_type,
)
from safescan_engines.health.ingredient_matcher import (
    filter_ingredient_tokens,
    split_ingredients,
)
from safescan_engines.legal_metrology.ai_parser import VisionLabelExtraction
from safescan_engines.ocr.field_extractor import extract_label_fields
from safescan_engines.schemas import ProductExtractionResult
from app.models.product import Product
from app.models.result import Result
from app.models.scan import Scan
from app.models.user import User
from app.schemas.analysis import (
    LegalMetrology,
    LegalMetrologyCheck,
    ProductAnalysisResponse,
)
from app.services.engine_adapter import (
    AI_UNSET,
    EngineAdapter,
    rebuild_summary_after_merge,
    sync_explanation_with_legal_metrology,
)


def _latest_product_scan(db: Session, user: User, product: Product) -> Optional[Scan]:
    return (
        db.query(Scan)
        .join(Result, Result.scan_id == Scan.id)
        .filter(
            Scan.user_id == user.id,
            Scan.product_id == product.id,
            Result.report_json.isnot(None),
        )
        .order_by(Scan.scanned_at.desc())
        .first()
    )


def get_latest_product_analysis(
    db: Session,
    user: User,
    product: Product,
) -> Optional[ProductAnalysisResponse]:
    scan = _latest_product_scan(db, user, product)
    if scan is None or scan.result is None or not scan.result.report_json:
        return None
    return ProductAnalysisResponse.model_validate_json(scan.result.report_json)


def _merge_scan_image_paths(
    existing_json: Optional[str],
    existing_primary: Optional[str],
    new_paths: Optional[list[str]],
    fallback_path: Optional[str],
) -> Optional[str]:
    paths: list[str] = []
    if existing_json:
        try:
            parsed = json.loads(existing_json)
            if isinstance(parsed, list):
                paths.extend(str(p) for p in parsed if p)
        except (TypeError, ValueError):
            pass
    if existing_primary:
        paths.append(existing_primary)
    if new_paths:
        paths.extend(str(p) for p in new_paths if p)
    elif fallback_path:
        paths.append(fallback_path)
    deduped = list(dict.fromkeys(paths))
    return json.dumps(deduped) if deduped else None


def _build_product_snapshot(
    response: ProductAnalysisResponse,
    product: Optional[Product],
    *,
    barcode: Optional[str] = None,
) -> str:
    payload = {
        "product_id": str(product.id) if product is not None and product.id is not None else None,
        "name": response.name,
        "brand": response.brand,
        "category": response.category,
        "sub_category": response.sub_category,
        "variant": response.variant,
        "barcode": response.barcode or barcode,
        "image_url": response.image_url,
        "source": response.source,
        "extraction_path": response.extraction_path,
        "enrichment_status": response.enrichment_status,
        "enrichment_sources": response.enrichment_sources,
        "is_unverified_web_data": response.is_unverified_web_data,
        "field_provenance": response.field_provenance,
    }
    return json.dumps(payload)


def _build_extraction_snapshot(response: ProductAnalysisResponse) -> str:
    payload = {
        "ingredients_text": response.ingredients_text,
        "ingredients_raw": response.ingredients_raw,
        "ingredients_list": response.ingredients_list,
        "nutrition_facts": response.nutrition_facts,
        "nutrition_per_serving": response.nutrition_per_serving,
        "field_sources": response.field_sources,
        "field_provenance": response.field_provenance,
        "enrichment_status": response.enrichment_status,
        "enrichment_sources": response.enrichment_sources,
        "is_unverified_web_data": response.is_unverified_web_data,
        "flagged_ingredients": [
            item.model_dump() if hasattr(item, "model_dump") else item
            for item in response.flagged_ingredients
        ],
        "score_factors": [
            item.model_dump() if hasattr(item, "model_dump") else item
            for item in response.score_factors
        ],
        "score_assumptions": list(response.score_assumptions or []),
        "extraction_notes": list(response.extraction_notes or []),
        "legal_metrology": response.legal_metrology.model_dump(),
        "raw_ocr_text": response.legal_metrology.raw_ocr_text,
    }
    return json.dumps(payload)


def _populate_result_snapshot(result: Result, response: ProductAnalysisResponse) -> None:
    overall_status = response.legal_metrology.overall_status
    result.health_score = response.score
    result.rating_tier = response.rating_tier
    result.nutri_score = response.nutri_score
    result.safety_score = response.safety_score
    result.score_status = response.score_status
    result.score_confidence = response.score_confidence
    result.score_assumptions_json = json.dumps(response.score_assumptions or [])
    result.is_compliant = overall_status == "compliant"
    result.overall_status = overall_status
    result.compliance_score = response.legal_metrology.compliance_score
    result.missing_fields = json.dumps(response.legal_metrology.missing_fields)
    result.alternatives_status = response.alternatives_status
    result.alternatives_reason = response.alternatives_reason
    result.alternatives_count = len(response.alternatives or [])
    result.extraction_snapshot_json = _build_extraction_snapshot(response)
    result.alternatives_snapshot_json = json.dumps(
        [alt.model_dump() for alt in (response.alternatives or [])]
    )
    result.report_json = response.model_dump_json()


def persist_analysis(
    db: Session,
    user: User,
    product: Product,
    *,
    ocr_text: Optional[str] = None,
    image_path: Optional[str] = None,
    image_paths: Optional[list[str]] = None,
    timings: Optional[dict[str, float]] = None,
    precomputed_ai_fields: Any = AI_UNSET,
    structured_extraction: Optional[ProductExtractionResult] = None,
) -> ProductAnalysisResponse:
    started = time.perf_counter()
    if ocr_text or isinstance(precomputed_ai_fields, VisionLabelExtraction) or structured_extraction is not None:
        _coalesce_ocr_into_product(
            product,
            ocr_text=ocr_text,
            precomputed_ai_fields=precomputed_ai_fields,
            structured_extraction=structured_extraction,
        )
    scan = Scan(
        user_id=user.id,
        product_id=product.id,
        barcode=product.barcode,
        image_path=image_path or (image_paths[0] if image_paths else None),
        image_paths_json=_merge_scan_image_paths(None, None, image_paths, image_path),
    )
    db.add(scan)
    try:
        db.flush()
        response = EngineAdapter().analyze_product(
            db,
            product,
            scan_id=str(scan.id),
            ocr_text=ocr_text,
            user_allergies=user.allergies,
            user_dietary_preferences=user.dietary_preferences,
            user_ingredient_preferences=user.ingredient_preferences,
            user_skin_type=user.skin_type,
            timings=timings,
            precomputed_ai_fields=precomputed_ai_fields,
            structured_extraction=structured_extraction,
        )
        product.health_score = response.score
        product.nutri_score = response.nutri_score
        product.safety_score = response.safety_score
        scan.product_snapshot_json = _build_product_snapshot(
            response, product, barcode=scan.barcode or product.barcode
        )
        result = Result(scan_id=scan.id)
        _populate_result_snapshot(result, response)
        db.add(result)
        db.commit()
        if timings is not None:
            total_ms = (time.perf_counter() - started) * 1000
            timings["db_ms"] = round(max(0.0, total_ms - timings.get("ai_ms", 0.0)), 1)
        return response
    except Exception:
        db.rollback()
        raise


def persist_unidentified_analysis(
    db: Session,
    user: User,
    *,
    ocr_text: Optional[str] = None,
    image_path: Optional[str] = None,
    image_paths: Optional[list[str]] = None,
    timings: Optional[dict[str, float]] = None,
    precomputed_ai_fields: Any = AI_UNSET,
    structured_extraction: Optional[ProductExtractionResult] = None,
    category_hint: Optional[str] = None,
    detected_barcode: Optional[str] = None,
) -> ProductAnalysisResponse:
    """Persist an OCR scan without inventing a linked product."""
    started = time.perf_counter()
    scan = Scan(
        user_id=user.id,
        product_id=None,
        barcode=detected_barcode,
        image_path=image_path or (image_paths[0] if image_paths else None),
        image_paths_json=_merge_scan_image_paths(None, None, image_paths, image_path),
    )
    db.add(scan)
    try:
        db.flush()
        response = EngineAdapter().analyze_unidentified_label(
            scan_id=str(scan.id),
            ocr_text=ocr_text,
            timings=timings,
            precomputed_ai_fields=precomputed_ai_fields,
            structured_extraction=structured_extraction,
            db=db,
            category_hint=category_hint,
            user_allergies=user.allergies,
            user_dietary_preferences=user.dietary_preferences,
            user_ingredient_preferences=user.ingredient_preferences,
        )
        scan.product_snapshot_json = _build_product_snapshot(
            response, None, barcode=scan.barcode
        )
        result = Result(scan_id=scan.id)
        _populate_result_snapshot(result, response)
        db.add(result)
        db.commit()
        if timings is not None:
            total_ms = (time.perf_counter() - started) * 1000
            timings["db_ms"] = round(max(0.0, total_ms - timings.get("ai_ms", 0.0)), 1)
        return response
    except Exception:
        db.rollback()
        raise


def _merge_legal_metrology(
    previous: LegalMetrology,
    current: LegalMetrology,
) -> LegalMetrology:
    value_fields = (
        "mrp",
        "net_quantity",
        "expiry_date",
        "manufacture_date",
        "batch_number",
        "manufacturer_name",
        "manufacturer_address",
        "consumer_care_details",
        "country_of_origin",
        "fssai_license_number",
        "isi_bis_number",
        "cdsco_license_number",
        "veg_non_veg_mark",
    )
    merged_values = {
        field: getattr(current, field) or getattr(previous, field)
        for field in value_fields
    }

    previous_checks = previous.clause_checks or previous.checks
    current_checks = current.clause_checks or current.checks
    checks_by_clause = {check.clause_id: check for check in previous_checks}
    checks = []
    for check in current_checks:
        prior = checks_by_clause.pop(check.clause_id, None)
        cur_norm = (check.check_status or check.status).casefold()
        prior_norm = (prior.check_status or prior.status).casefold() if prior is not None else ""
        if (
            prior is not None
            and cur_norm in {"missing", "unknown", "insufficient_data", "unable_to_verify"}
            and prior_norm in {"pass", "compliant", "verified"}
        ):
            checks.append(prior)
        else:
            checks.append(check)
    checks.extend(checks_by_clause.values())

    statuses = dict(previous.field_statuses)
    if "Consumer care details" in statuses and "Consumer care" not in statuses:
        statuses["Consumer care"] = statuses.pop("Consumer care details")
    for field, status in current.field_statuses.items():
        old_status = statuses.get(field, "").casefold().replace("_", "")
        new_status = status.casefold().replace("_", "")
        if not (new_status in {"missing", "unabletoverify", "insufficientdata"} and old_status in {
            "compliant",
            "verified",
            "pass",
        }):
            statuses[field] = status

    field_keys = {
        "mrp": "mrp",
        "net_quantity": "net_quantity",
        "expiry_date": "expiry_date",
        "manufacture_date": "manufacture_date",
        "batch_number": "batch_number",
        "manufacturer_name": "manufacturer_name",
        "manufacturer_address": "manufacturer_address",
        "consumer_care_details": "consumer_care_details",
        "country_of_origin": "country_of_origin",
        "fssai_license_number": "fssai_license_number",
    }
    field_labels = {
        "mrp": "MRP",
        "net_quantity": "Net quantity",
        "expiry_date": "Expiry date",
        "manufacture_date": "Manufacture date",
        "batch_number": "Batch number",
        "manufacturer_name": "Manufacturer",
        "manufacturer_address": "Manufacturer address",
        "consumer_care_details": "Consumer care",
        "country_of_origin": "Country of origin",
        "fssai_license_number": "FSSAI license",
    }
    for field, val in merged_values.items():
        if val:
            label = field_labels[field]
            cur_status = statuses.get(label, "").casefold().replace("_", "")
            if cur_status in {"", "missing"}:
                statuses[label] = "compliant"

    resolved_by_check = {
        check.field
        for check in checks
        if check.field and check.status.casefold() in {"pass", "compliant", "verified"}
    }
    verified_labels = list(
        dict.fromkeys(
            [
                *previous.verified_fields,
                *current.verified_fields,
                *(
                    label
                    for label, status in statuses.items()
                    if status.casefold().replace("_", "") in {"compliant", "verified", "pass"}
                ),
                *(
                    field_labels[field]
                    for field in resolved_by_check
                    if field in field_labels
                ),
            ]
        )
    )
    missing_fields = list(
        dict.fromkeys(
            field
            for field in (*current.missing_fields, *previous.missing_fields)
            if not merged_values.get(field_keys.get(field, field))
            and field not in resolved_by_check
            and field_labels.get(field) not in verified_labels
        )
    )
    current_has_failure = any(
        (check.check_status or check.status).casefold() in {"fail", "non_compliant", "noncompliant"}
        for check in checks
    )
    mandatory_clause_ids = {
        "6(1)(a)", "6(1)(b)", "6(1)(c)", "6(1)(d)",
        "6(1)(da)", "6(1)(e)", "6(2)", "6(3)",
    }
    mandatory_checks = [
        check for check in checks if check.clause_id in mandatory_clause_ids
    ]
    compliance_score = (
        round(
            sum(
                (check.check_status or check.status).casefold() in {"pass", "compliant", "verified"}
                for check in mandatory_checks
            )
            / len(mandatory_checks)
            * 100,
            1,
        )
        if mandatory_checks
        else current.compliance_score
    )
    all_mandatory_pass = bool(mandatory_checks) and all(
        (check.check_status or check.status).casefold() in {"pass", "compliant", "verified"}
        for check in mandatory_checks
    )
    failed_fields = list(
        dict.fromkeys(
            check.field
            for check in checks
            if check.field
            and (check.check_status or check.status).casefold() in {"fail", "non_compliant", "noncompliant"}
        )
    )
    missing_required_fields = list(
        dict.fromkeys(
            check.field
            for check in mandatory_checks
            if check.field
            and (check.check_status or check.status).casefold()
            not in {"pass", "compliant", "verified", "fail", "non_compliant", "noncompliant"}
        )
    )
    if current_has_failure:
        merged_overall_status = "non_compliant"
    elif all_mandatory_pass or current.overall_status == "compliant" or previous.overall_status == "compliant":
        merged_overall_status = "compliant"
    else:
        merged_overall_status = "insufficient_data"

    merged_confidences = {**previous.field_confidences, **current.field_confidences}
    merged_sources = {**previous.field_sources, **current.field_sources}
    notes = list(dict.fromkeys(filter(None, (previous.notes, current.notes))))
    return current.model_copy(
        update={
            **merged_values,
            "overall_status": merged_overall_status,
            "compliant": merged_overall_status == "compliant",
            "compliance_score": compliance_score,
            "missing_fields": missing_fields if merged_overall_status != "compliant" else [],
            "missing_required_fields": missing_required_fields if merged_overall_status != "compliant" else [],
            "failed_fields": failed_fields,
            "field_statuses": statuses,
            "field_confidences": merged_confidences,
            "field_sources": merged_sources,
            "verified_fields": verified_labels,
            "checks": checks,
            "clause_checks": checks,
            "verified_declarations": verified_labels,
            "raw_ocr_text": current.raw_ocr_text or previous.raw_ocr_text,
            "notes": " ".join(notes) or None,
        }
    )


def _coalesce_ocr_into_product(
    product: Product,
    *,
    ocr_text: Optional[str],
    precomputed_ai_fields: Any,
    previous: Optional[ProductAnalysisResponse] = None,
    structured_extraction: Optional[ProductExtractionResult] = None,
) -> None:
    """Coalesce Tier 3 Vision/OCR data into a sparse DB product without overwriting Tier 1/2 facts."""
    from safescan_engines.legal_metrology.ai_parser import product_extraction_to_vision_extraction

    existing_off: dict[str, Any] = {}
    if isinstance(product.off_data, str) and product.off_data.strip():
        try:
            parsed = json.loads(product.off_data)
            if isinstance(parsed, Mapping):
                existing_off = dict(parsed)
        except json.JSONDecodeError:
            existing_off = {}
    elif isinstance(product.off_data, Mapping):
        existing_off = dict(product.off_data)

    eff_structured = structured_extraction or getattr(precomputed_ai_fields, "_structured_extraction", None)
    vision = (
        product_extraction_to_vision_extraction(eff_structured)
        if eff_structured is not None
        else (
            precomputed_ai_fields
            if isinstance(precomputed_ai_fields, VisionLabelExtraction)
            else None
        )
    )
    incoming_tokens: list[str] = []
    if previous and previous.ingredients_list:
        incoming_tokens.extend(previous.ingredients_list)
    if vision is not None and vision.ingredients:
        incoming_tokens.extend(vision.ingredients)
    if ocr_text and ocr_text.strip():
        extracted_ing = extract_label_fields(ocr_text).ingredients_text
        if extracted_ing:
            incoming_tokens.extend(split_ingredients(extracted_ing))

    incoming_nutriments: dict[str, float] = {}
    nutr_raw: dict[str, Any] = {}
    if previous and previous.nutrition_facts:
        nutr_raw.update(previous.nutrition_facts)
    if vision is not None and vision.nutrition_facts:
        nutr_raw.update(vision.nutrition_facts)
    if nutr_raw:
        norm = normalize_nutrition_units(nutr_raw)
        key_map = {
            "energy_kcal": "energy-kcal_100g",
            "energy_kj": "energy-kj_100g",
            "sugars_g": "sugars_100g",
            "added_sugars_g": "added-sugars_100g",
            "saturated_fat_g": "saturated-fat_100g",
            "trans_fat_g": "trans-fat_100g",
            "sodium_mg": "sodium-mg_100g",
            "salt_g": "salt_100g",
            "fiber_g": "fiber_100g",
            "protein_g": "proteins_100g",
            "fat_g": "fat_100g",
            "carbohydrates_g": "carbohydrates_100g",
            "fvl_percent": "fruits-vegetables-nuts_100g",
        }
        for src_key, dst_key in key_map.items():
            if src_key in norm:
                incoming_nutriments[dst_key] = norm[src_key]

    existing_ing_tokens = split_ingredients(product.ingredients_text)
    filtered_incoming_tokens = filter_ingredient_tokens(incoming_tokens)
    incoming_off: dict[str, Any] = {}
    if filtered_incoming_tokens:
        incoming_off["ingredients_text"] = ", ".join(filtered_incoming_tokens)
    if incoming_nutriments:
        incoming_off["nutriments"] = incoming_nutriments
    if vision is not None:
        if vision.product_name:
            incoming_off["product_name"] = vision.product_name
        if vision.brand:
            incoming_off["brands"] = vision.brand
        if vision.net_quantity:
            incoming_off["quantity"] = vision.net_quantity
        if vision.category in {"food", "cosmetic"}:
            incoming_off["_safescan_inferred_category"] = vision.category
        if vision.allergens and vision.category != "cosmetic":
            incoming_off["_safescan_allergens"] = list(vision.allergens)
        if vision.fssai_license_number and vision.category != "cosmetic":
            incoming_off["_safescan_fssai_license"] = vision.fssai_license_number
        if vision.cdsco_license_number and vision.category == "cosmetic":
            incoming_off["_safescan_cdsco_license"] = vision.cdsco_license_number
    if eff_structured is not None and eff_structured.score_assumptions and (vision is None or vision.category != "cosmetic"):
        incoming_off["_safescan_score_assumptions"] = list(eff_structured.score_assumptions)

    # Ensure existing DB ingredients_text is included in merge_product_records seed.
    if product.ingredients_text and not existing_off.get("ingredients_text"):
        existing_off["ingredients_text"] = product.ingredients_text

    if incoming_off:
        merged_off = merge_product_records(existing_off, incoming_off)
        product.off_data = json.dumps(merged_off)
        merged_ing_tokens = filter_ingredient_tokens(
            [
                *existing_ing_tokens,
                *split_ingredients(str(merged_off.get("ingredients_text") or "")),
            ]
        )
        if merged_ing_tokens:
            product.ingredients_text = ", ".join(merged_ing_tokens)
        if (not product.name or product.name == "Unknown") and merged_off.get("product_name"):
            product.name = str(merged_off["product_name"])
        if not product.brand and merged_off.get("brands"):
            product.brand = str(merged_off["brands"])
        if (not product.category or product.category == "unknown") and merged_off.get("_safescan_inferred_category"):
            product.category = str(merged_off["_safescan_inferred_category"])


def update_existing_scan_analysis(
    db: Session,
    user: User,
    scan: Scan,
    *,
    ocr_text: Optional[str],
    image_path: Optional[str] = None,
    image_paths: Optional[list[str]] = None,
    timings: Optional[dict[str, float]] = None,
    precomputed_ai_fields: Any = AI_UNSET,
    structured_extraction: Optional[ProductExtractionResult] = None,
) -> ProductAnalysisResponse:
    """Merge a new label photo into an existing user's scan and report."""
    started = time.perf_counter()
    try:
        previous = get_persisted_analysis(db, scan)
        adapter = EngineAdapter()
        if scan.product is not None:
            _coalesce_ocr_into_product(
                scan.product,
                ocr_text=ocr_text,
                precomputed_ai_fields=precomputed_ai_fields,
                previous=previous,
                structured_extraction=structured_extraction,
            )
            response = adapter.analyze_product(
                db,
                scan.product,
                scan_id=str(scan.id),
                ocr_text=ocr_text,
                user_allergies=user.allergies,
                user_ingredient_preferences=user.ingredient_preferences,
                user_skin_type=user.skin_type,
                timings=timings,
                precomputed_ai_fields=precomputed_ai_fields,
                structured_extraction=structured_extraction,
            )
        else:
            response = adapter.analyze_unidentified_label(
                scan_id=str(scan.id),
                ocr_text=ocr_text,
                timings=timings,
                precomputed_ai_fields=precomputed_ai_fields,
                structured_extraction=structured_extraction,
                db=db,
                user_allergies=user.allergies,
                user_dietary_preferences=user.dietary_preferences,
                user_ingredient_preferences=user.ingredient_preferences,
            )

        if scan.product is not None:
            scan.product.health_score = response.score
            scan.product.nutri_score = response.nutri_score
            scan.product.safety_score = response.safety_score

        if previous is not None:
            previous_provenance = previous.field_provenance or {}
            previous_web_fields = {
                name for name, item in previous_provenance.items()
                if isinstance(item, Mapping) and item.get("source") in {"web_search", "off"}
            }
            current_label_fields = {
                name for name, source in (response.field_sources or {}).items()
                if source in {"ocr", "vision", "vision_fallback_model"}
                or source.startswith("panel_")
            }
            merged_legal = _merge_legal_metrology(
                previous.legal_metrology,
                response.legal_metrology,
            )
            merged_nutrition = dict(response.nutrition_facts or {})
            if not ("nutrition_per_100g" in previous_web_fields and "nutrition_per_100g" in current_label_fields):
                merged_nutrition = {**merged_nutrition, **(previous.nutrition_facts or {})}
            if "ingredients" in previous_web_fields and "ingredients" in current_label_fields:
                merged_ingredients_list = filter_ingredient_tokens(response.ingredients_list or [])
            else:
                merged_ingredients_list = filter_ingredient_tokens(
                    [*(previous.ingredients_list or []), *(response.ingredients_list or [])]
                )
            merged_nutri_score = response.nutri_score or previous.nutri_score
            merged_safety_score = (
                response.safety_score
                if response.safety_score is not None
                else previous.safety_score
            )
            has_current_real_score = response.score is not None and (
                bool(response.nutri_score) or response.safety_score is not None
            )
            if has_current_real_score:
                merged_score = response.score
                merged_rating_tier = response.rating_tier
                merged_rating_label = response.rating_label
                merged_score_status = response.score_status
                merged_score_confidence = response.score_confidence
                merged_score_reason = response.score_reason
                merged_missing_score_fields = response.missing_score_fields
                merged_score_factors = response.score_factors
                merged_score_assumptions = response.score_assumptions
            elif previous.score is not None:
                merged_score = previous.score
                merged_rating_tier = previous.rating_tier
                merged_rating_label = previous.rating_label
                merged_score_status = previous.score_status
                merged_score_confidence = previous.score_confidence
                merged_score_reason = previous.score_reason
                merged_missing_score_fields = previous.missing_score_fields
                merged_score_factors = previous.score_factors
                merged_score_assumptions = previous.score_assumptions
            else:
                merged_score = response.score
                merged_rating_tier = response.rating_tier
                merged_rating_label = response.rating_label
                merged_score_status = response.score_status
                merged_score_confidence = response.score_confidence
                merged_score_reason = response.score_reason
                merged_missing_score_fields = response.missing_score_fields
                merged_score_factors = response.score_factors
                merged_score_assumptions = response.score_assumptions
            merged_category = previous.category or response.category
            if merged_category == "cosmetic":
                merged_nutri_score = None
                merged_nutrition = {}
            base_negatives = list(dict.fromkeys(response.negative_points))
            if (
                merged_category == "food"
                and merged_nutri_score
                and merged_nutrition
            ):
                base_negatives = [
                    item
                    for item in base_negatives
                    if "Nutri-Score unavailable" not in item
                    and "Nutri-Score unavailable:" not in item
                ]
            elif merged_category == "cosmetic" and merged_safety_score is not None:
                base_negatives = [
                    item
                    for item in base_negatives
                    if "Cosmetic safety score unavailable" not in item
                ]

            pos_points, neg_points = sync_explanation_with_legal_metrology(
                merged_legal,
                positive_points=list(
                    dict.fromkeys((*previous.positive_points, *response.positive_points))
                ),
                negative_points=base_negatives,
                ingredients_count=len(merged_ingredients_list or []),
            )
            merged_summary = rebuild_summary_after_merge(
                summary=response.summary,
                legal=merged_legal,
                category=merged_category,
                nutri_score=merged_nutri_score,
                safety_score=merged_safety_score,
                nutrition_facts=merged_nutrition,
            )
            merged_expired = bool(previous.product_expired or response.product_expired)
            merged_expiry_warning = response.expiry_warning or previous.expiry_warning
            response = response.model_copy(
                update={
                    "name": previous.name or response.name,
                    "brand": previous.brand or response.brand,
                    "category": merged_category,
                    "sub_category": response.sub_category or previous.sub_category,
                    "product_type": normalize_product_type(merged_category),
                    "image_url": previous.image_url or response.image_url,
                    "quantity": previous.quantity or response.quantity,
                    "categories_tags": previous.categories_tags or response.categories_tags,
                    "labels_tags": previous.labels_tags or response.labels_tags,
                    "nova_group": (
                        previous.nova_group
                        if previous.nova_group is not None
                        else response.nova_group
                    ),
                    "nutri_score": merged_nutri_score,
                    "safety_score": merged_safety_score,
                    "score": merged_score,
                    "rating_tier": merged_rating_tier,
                    "rating_label": merged_rating_label,
                    "score_status": merged_score_status,
                    "score_confidence": merged_score_confidence,
                    "score_reason": merged_score_reason,
                    "missing_score_fields": merged_missing_score_fields,
                    "score_factors": merged_score_factors,
                    "score_assumptions": merged_score_assumptions,
                    "product_expired": merged_expired,
                    "expiry_warning": merged_expiry_warning,
                    "warnings": list(dict.fromkeys([*(previous.warnings or []), *(response.warnings or [])])),
                    "summary": merged_summary,
                    "ingredients_text": ", ".join(merged_ingredients_list)
                    if merged_ingredients_list
                    else (response.ingredients_text or previous.ingredients_text),
                    "ingredients_list": merged_ingredients_list,
                    "source": response.source or previous.source,
                    "source_urls": list(
                        dict.fromkeys([*(previous.source_urls or []), *(response.source_urls or [])])
                    ),
                    "nutrition_facts": merged_nutrition,
                    "field_provenance": {
                        **previous_provenance,
                        **(response.field_provenance or {}),
                        **{
                            field: {"source": response.field_sources[field], "confidence": "high"}
                            for field in current_label_fields
                            if field in previous_web_fields and field in response.field_sources
                        },
                    },
                    "positive_points": pos_points,
                    "negative_points": neg_points,
                    "legal_metrology": merged_legal,
                    "alternatives": response.alternatives or previous.alternatives,
                    "alternatives_status": (
                        response.alternatives_status
                        if response.alternatives
                        else previous.alternatives_status
                        if previous.alternatives
                        else response.alternatives_status
                    ),
                    "alternatives_reason": (
                        response.alternatives_reason
                        if not (response.alternatives or previous.alternatives)
                        else None
                    ),
                    "pack_verified": merged_legal.compliant,
                }
            )

        scan.image_paths_json = _merge_scan_image_paths(
            scan.image_paths_json,
            scan.image_path,
            image_paths,
            image_path,
        )
        scan.image_path = image_path or scan.image_path
        scan.product_snapshot_json = _build_product_snapshot(
            response, scan.product, barcode=scan.barcode
        )
        if scan.result is None:
            result = Result(scan_id=scan.id)
            db.add(result)
        else:
            result = scan.result
        _populate_result_snapshot(result, response)
        db.commit()
        if timings is not None:
            total_ms = (time.perf_counter() - started) * 1000
            timings["db_ms"] = round(max(0.0, total_ms - timings.get("ai_ms", 0.0)), 1)
        return response
    except Exception:
        db.rollback()
        raise


def confirm_legal_metrology_field(
    db: Session,
    scan: Scan,
    analysis: ProductAnalysisResponse,
    *,
    field: str,
    value: str,
) -> ProductAnalysisResponse:
    """Persist a user's confirmation of a printed legal declaration."""
    normalized_value = value.strip()
    if not normalized_value:
        raise ValueError("A confirmed value cannot be empty")

    labels = {
        "mrp": "MRP",
        "net_quantity": "Net quantity",
        "manufacture_date": "Manufacture date",
        "expiry_date": "Expiry date",
        "batch_number": "Batch number",
        "manufacturer_name": "Manufacturer",
        "manufacturer_address": "Manufacturer address",
        "consumer_care_details": "Consumer care",
        "country_of_origin": "Country of origin",
        "fssai_license_number": "FSSAI license",
    }
    if field not in labels:
        raise ValueError("Unsupported legal-metrology field")

    clause_ids = {
        "mrp": ("6(1)(e)", "6(3)"),
        "net_quantity": ("6(1)(c)",),
        "manufacture_date": ("6(1)(d)",),
        "expiry_date": ("6(1)(da)",),
        "manufacturer_name": ("6(1)(a)",),
        "country_of_origin": ("6(1)(aa)",),
        "consumer_care_details": ("6(2)",),
    }
    legal = analysis.legal_metrology
    clause_checks = list(legal.clause_checks or legal.checks)
    target_clause_ids = clause_ids.get(field, ())
    matching = [
        check
        for check in clause_checks
        if check.field == field or check.clause_id in target_clause_ids
    ]
    if matching:
        clause_checks = [
            check.model_copy(
                update={
                    "status": "pass",
                    "check_status": "pass",
                    "field": field,
                    "extracted_value": normalized_value,
                    "source": "user_confirmed",
                    "note": "Value confirmed by the user from the package label.",
                    "reason": "Value confirmed by the user from the package label.",
                }
            )
            if check.field == field or check.clause_id in target_clause_ids
            else check
            for check in clause_checks
        ]
    else:
        clause_checks.append(
            LegalMetrologyCheck(
                clause_id=(
                    target_clause_ids[0]
                    if target_clause_ids
                    else f"manual.{field}"
                ),
                title=labels[field],
                status="pass",
                check_status="pass",
                field=field,
                extracted_value=normalized_value,
                source="user_confirmed",
                note="Value confirmed by the user from the package label.",
                reason="Value confirmed by the user from the package label.",
            )
        )

    statuses = dict(legal.field_statuses)
    statuses[labels[field]] = "compliant"
    verified = list(
        dict.fromkeys((*legal.verified_fields, labels[field]))
    )
    missing = [
        item
        for item in legal.missing_fields
        if item not in {field, labels[field]}
    ]
    failed_fields = list(
        dict.fromkeys(
            c.field
            for c in clause_checks
            if c.field and (c.check_status or c.status).casefold() in {"fail", "non_compliant", "noncompliant"}
        )
    )
    missing_required_fields = [
        item
        for item in legal.missing_required_fields
        if item not in {field, labels[field]} and item not in set(failed_fields)
    ]
    has_fail_clause = any(
        (c.check_status or c.status).casefold() in {"fail", "non_compliant", "noncompliant"}
        for c in clause_checks
    )
    total_tracked = len(verified) + len(missing)
    updated_compliance_score = (
        round((len(verified) / total_tracked) * 100.0, 1)
        if total_tracked > 0
        else legal.compliance_score
    )
    if has_fail_clause:
        updated_overall_status = "non_compliant"
    elif len(missing) == 0 and len(missing_required_fields) == 0:
        updated_overall_status = "compliant"
    else:
        updated_overall_status = "insufficient_data"

    updated_sources = dict(legal.field_sources)
    updated_sources[field] = "user_confirmed"
    updated_legal = legal.model_copy(
        update={
            field: normalized_value,
            "overall_status": updated_overall_status,
            "compliant": updated_overall_status == "compliant",
            "compliance_score": updated_compliance_score,
            "field_statuses": statuses,
            "field_sources": updated_sources,
            "missing_fields": missing,
            "missing_required_fields": missing_required_fields,
            "failed_fields": failed_fields,
            "verified_fields": verified,
            "verified_declarations": verified,
            "checks": clause_checks,
            "clause_checks": clause_checks,
        }
    )
    pos_points, neg_points = sync_explanation_with_legal_metrology(
        updated_legal,
        positive_points=analysis.positive_points,
        negative_points=analysis.negative_points,
        ingredients_count=len(analysis.ingredients_list or []),
    )
    updated_summary = rebuild_summary_after_merge(
        summary=analysis.summary,
        legal=updated_legal,
        category=analysis.category,
        nutri_score=analysis.nutri_score,
        safety_score=analysis.safety_score,
        nutrition_facts=analysis.nutrition_facts,
    )
    updated_analysis = analysis.model_copy(
        update={
            "legal_metrology": updated_legal,
            "pack_verified": updated_legal.compliant,
            "summary": updated_summary,
            "positive_points": pos_points,
            "negative_points": neg_points,
        }
    )

    try:
        if scan.result is None:
            raise ValueError("Analysis result not found")
        _populate_result_snapshot(scan.result, updated_analysis)
        db.commit()
        return updated_analysis
    except Exception:
        db.rollback()
        raise


def get_persisted_analysis(
    db: Session,
    scan: Scan,
) -> Optional[ProductAnalysisResponse]:
    if scan.result is None or not scan.result.report_json:
        return None
    return ProductAnalysisResponse.model_validate_json(scan.result.report_json)
