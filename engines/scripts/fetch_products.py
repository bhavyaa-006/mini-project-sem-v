"""Fetch Indian OFF/OBF products and cache them in the backend Neon products table."""

import argparse
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

ENGINE_ROOT = Path(__file__).resolve().parents[1]
if str(ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(ENGINE_ROOT))

from scripts._backend_db import configure_backend_db


API_ROOTS = {
    "food": "https://world.openfoodfacts.org",
    "cosmetic": "https://world.openbeautyfacts.org",
}
SEARCH_CATEGORIES = (
    ("food", "biscuits"),
    ("food", "snacks"),
    ("food", "dairy"),
    ("food", "beverages"),
    ("food", "noodles"),
    ("food", "chocolates"),
    ("cosmetic", "skin-care"),
    ("cosmetic", "shampoos"),
    ("cosmetic", "soaps"),
    ("cosmetic", "sunscreens"),
)
COSMETIC_SEARCH_CATEGORIES = tuple(
    ("cosmetic", category)
    for category in (
        "skin-care",
        "shampoos",
        "soaps",
        "sunscreens",
        "face-creams",
        "toothpastes",
        "hair-care",
    )
)
FIELDS = ",".join((
    "code",
    "product_name",
    "product_name_en",
    "brands",
    "ingredients_text",
    "nutriments",
    "quantity",
    "image_url",
    "categories_tags",
    "countries_tags",
))


@dataclass(frozen=True)
class Candidate:
    domain: str
    search_category: str
    raw: dict[str, Any]

    @property
    def barcode(self) -> str:
        return str(self.raw.get("code") or "").strip()

    @property
    def name(self) -> str:
        return str(
            self.raw.get("product_name") or self.raw.get("product_name_en") or ""
        ).strip()

    @property
    def brand(self) -> str:
        return str(self.raw.get("brands") or "").strip()

    @property
    def ingredients(self) -> str:
        return str(self.raw.get("ingredients_text") or "").strip()

    def rank(self) -> tuple[int, int, int, int, int, str]:
        nutrients = self.raw.get("nutriments")
        has_nutrients = isinstance(nutrients, dict) and any(
            value not in (None, "") for value in nutrients.values()
        )
        return (
            int(self.barcode.startswith("890")),
            int(bool(self.name)),
            int(bool(self.brand)),
            int(bool(self.ingredients)),
            int(self.domain == "cosmetic" or has_nutrients),
            self.barcode,
        )


def _request_products(
    client: httpx.Client,
    domain: str,
    category: str,
    page: int,
    retries: int,
) -> list[dict[str, Any]]:
    response: httpx.Response | None = None
    url = f"{API_ROOTS[domain]}/api/v2/search"
    params = {
        "countries_tags_en": "India",
        "categories_tags_en": category,
        "page": page,
        "page_size": 100,
        "fields": FIELDS,
    }
    for attempt in range(retries + 1):
        try:
            response = client.get(url, params=params)
            if response.status_code == 429 or response.status_code >= 500:
                if attempt < retries:
                    retry_after = response.headers.get("Retry-After")
                    delay = (
                        float(retry_after)
                        if retry_after and retry_after.isdigit()
                        else 2**attempt
                    )
                    time.sleep(max(1.0, delay))
                    continue
            response.raise_for_status()
            payload = response.json()
            products = payload.get("products")
            if not isinstance(products, list):
                raise RuntimeError(f"Unexpected {domain} search response for {category}")
            return [item for item in products if isinstance(item, dict)]
        except (httpx.HTTPError, ValueError) as exc:
            if attempt >= retries:
                raise RuntimeError(
                    f"{domain} search failed for {category}, page {page}"
                ) from exc
            time.sleep(2**attempt)
    if response is None:
        raise RuntimeError(f"No response from {domain} for {category}, page {page}")
    response.raise_for_status()
    raise RuntimeError(f"Could not read {domain} results for {category}, page {page}")


def fetch_candidates(
    target: int,
    delay: float,
    max_pages: int,
    retries: int,
    user_agent: str,
    cosmetic_only: bool = False,
) -> list[Candidate]:
    categories = COSMETIC_SEARCH_CATEGORIES if cosmetic_only else SEARCH_CATEGORIES
    active_domains = sorted({domain for domain, _ in categories})
    domain_category_counts = {
        domain: sum(row_domain == domain for row_domain, _ in categories)
        for domain in active_domains
    }
    if cosmetic_only:
        domain_targets = {"cosmetic": target}
    else:
        food_category_count = domain_category_counts["food"]
        cosmetic_category_count = domain_category_counts["cosmetic"]
        food_target = target * food_category_count // len(categories)
        domain_targets = {
            "food": food_target,
            "cosmetic": target - food_target,
        }
    per_category = {
        domain: max(
            1,
            (domain_targets[domain] + domain_category_counts[domain] - 1)
            // domain_category_counts[domain],
        )
        for domain in active_domains
    }
    selected: dict[str, dict[str, Candidate]] = {domain: {} for domain in active_domains}
    domain_candidates: dict[str, dict[str, Candidate]] = {
        domain: {} for domain in active_domains
    }
    headers = {"User-Agent": user_agent, "Accept": "application/json"}
    timeout = httpx.Timeout(30.0, connect=10.0)

    with httpx.Client(headers=headers, timeout=timeout, follow_redirects=True) as client:
        for index, (domain, category) in enumerate(categories):
            category_rows: dict[str, Candidate] = {}
            for page in range(1, max_pages + 1):
                if index or page > 1:
                    time.sleep(delay)
                try:
                    products = _request_products(
                        client, domain, category, page, retries
                    )
                except RuntimeError as exc:
                    print(f"Warning: {exc}; continuing with other categories.")
                    break
                for raw in products:
                    candidate = Candidate(domain, category, raw)
                    if (
                        not candidate.barcode
                        or len(candidate.barcode) > 50
                        or not candidate.name
                    ):
                        continue
                    category_rows.setdefault(candidate.barcode, candidate)
                    domain_candidates[domain].setdefault(candidate.barcode, candidate)
                if len(category_rows) >= per_category[domain] * 3 or len(products) < 100:
                    break

            ranked = sorted(
                category_rows.values(), key=lambda item: item.rank(), reverse=True
            )
            for candidate in ranked[:per_category[domain]]:
                selected[domain].setdefault(candidate.barcode, candidate)
            print(
                f"{domain}:{category}: received={len(category_rows)} "
                f"selected={min(len(ranked), per_category[domain])}"
            )

    for domain, candidates in domain_candidates.items():
        ranked = sorted(candidates.values(), key=lambda item: item.rank(), reverse=True)
        for candidate in ranked:
            if len(selected[domain]) >= domain_targets[domain]:
                break
            selected[domain].setdefault(candidate.barcode, candidate)

    combined: dict[str, Candidate] = {}
    for domain in active_domains:
        for candidate in selected[domain].values():
            combined.setdefault(candidate.barcode, candidate)
    return sorted(combined.values(), key=lambda item: item.rank(), reverse=True)[:target]


def upsert_products(candidates: list[Candidate], session_factory, max_total: int) -> tuple[int, int, int]:
    from app.models.product import Product

    inserted = 0
    updated = 0
    with session_factory() as session:
        existing_products = session.query(Product).all()
        existing_by_barcode = {
            product.barcode: product for product in existing_products if product.barcode
        }
        capacity = max(0, max_total - len(existing_products))
        ordered = sorted(
            candidates,
            key=lambda item: (
                item.barcode in existing_by_barcode,
                item.rank(),
            ),
            reverse=True,
        )
        selected: list[Candidate] = []
        seen: set[str] = set()
        for candidate in ordered:
            if candidate.barcode in seen:
                continue
            seen.add(candidate.barcode)
            if candidate.barcode in existing_by_barcode:
                selected.append(candidate)
            elif capacity:
                selected.append(candidate)
                capacity -= 1

        for candidate in selected:
            raw = candidate.raw
            fields = {
                "name": candidate.name[:255],
                "brand": candidate.brand[:255] or None,
                "category": candidate.domain,
                "ingredients_text": candidate.ingredients or None,
                "image_url": str(raw.get("image_url") or "")[:500] or None,
                "off_data": json.dumps(
                    raw, ensure_ascii=False, separators=(",", ":")
                ),
            }
            product = existing_by_barcode.get(candidate.barcode)
            if product is None:
                product = Product(barcode=candidate.barcode, **fields)
                session.add(product)
                existing_by_barcode[candidate.barcode] = product
                inserted += 1
            else:
                for field, value in fields.items():
                    setattr(product, field, value)
                updated += 1
        session.commit()
    return inserted, updated, len(selected)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-url", default=None, help="Override DATABASE_URL from backend/.env")
    parser.add_argument("--target", type=int, default=125)
    parser.add_argument(
        "--cosmetic-only",
        action="store_true",
        help="Fetch and upsert only Open Beauty Facts products",
    )
    parser.add_argument("--minimum", type=int, default=100)
    parser.add_argument("--minimum-food", type=int, default=50)
    parser.add_argument("--minimum-cosmetic", type=int, default=20)
    parser.add_argument("--max-total", type=int, default=150)
    parser.add_argument("--delay", type=float, default=1.2)
    parser.add_argument("--max-pages", type=int, default=3)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--user-agent", default="SafeScanCatalogSeeder/1.0")
    args = parser.parse_args()
    if (
        args.target < args.minimum
        or args.minimum < 1
        or args.max_total < 1
        or min(args.minimum_food, args.minimum_cosmetic) < 0
    ):
        parser.error("Invalid target, minimum, or max-total values")
    if args.delay < 0 or args.max_pages < 1 or args.retries < 0:
        parser.error("delay must be non-negative; max-pages positive; retries non-negative")

    session_factory, engine = configure_backend_db(args.db_url)
    try:
        candidates = fetch_candidates(
            target=args.target,
            delay=args.delay,
            max_pages=args.max_pages,
            retries=args.retries,
            user_agent=args.user_agent,
            cosmetic_only=args.cosmetic_only,
        )
        if len(candidates) < args.minimum:
            raise SystemExit(
                f"Only {len(candidates)} unique products met the minimum "
                f"of {args.minimum}; nothing was written."
            )
        food_count = sum(item.domain == "food" for item in candidates)
        cosmetic_count = len(candidates) - food_count
        if (
            (not args.cosmetic_only and food_count < args.minimum_food)
            or cosmetic_count < args.minimum_cosmetic
        ):
            raise SystemExit(
                f"Only food={food_count}, cosmetic={cosmetic_count} products were available; "
                f"required food>={args.minimum_food}, cosmetic>={args.minimum_cosmetic}. "
                "Nothing was written."
            )
        inserted, updated, upserted = upsert_products(
            candidates, session_factory, args.max_total
        )
        india_890_count = sum(item.barcode.startswith("890") for item in candidates)
        print(
            f"Fetched {len(candidates)} unique products; upserted={upserted} "
            f"(food={food_count}, cosmetic={cosmetic_count}, GS1-India-890={india_890_count}; "
            f"inserted={inserted}, updated={updated})."
        )
        for item in candidates[:12]:
            print(
                f"{item.domain}: {item.name[:70]} | "
                f"{item.brand[:50]} | {item.barcode}"
            )
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
