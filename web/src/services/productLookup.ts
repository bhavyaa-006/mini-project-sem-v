import type {
  NutriScoreGrade,
  ProductAnalysis,
  ProductCategory,
  ProductLookupSource,
  ProductNutriments,
  ProductSourceType,
} from '../types/api';
import { popularProducts } from '../mockData';
import { analyzeProductSafety } from './safetyAnalyzer';
import { getStrictCategoryAlternatives } from './alternativesEngine';

export interface OpenFactsRawProduct {
  code?: string;
  product_name?: string;
  product_name_en?: string;
  brands?: string;
  quantity?: string;
  image_url?: string;
  image_front_url?: string;
  image_front_small_url?: string;
  categories?: string;
  categories_tags?: string[];
  ingredients_text?: string;
  ingredients_text_en?: string;
  ingredients?: Array<{ text?: string; id?: string }>;
  allergens?: string;
  allergens_tags?: string[];
  additives_tags?: string[];
  nutriments?: Record<string, number | string>;
  nutriscore_grade?: string;
  nova_group?: number;
  ecoscore_grade?: string;
  manufacturing_places?: string;
  countries?: string;
  expiration_date?: string;
  [key: string]: unknown;
}

interface LookupSourceConfig {
  source: Exclude<ProductLookupSource, 'SafeScan Demo'>;
  sourceType: Exclude<ProductSourceType, 'curated_demo' | 'fastapi_backend'>;
  buildUrl: (barcode: string) => string;
}

const LOOKUP_SOURCES: LookupSourceConfig[] = [
  {
    source: 'Open Food Facts',
    sourceType: 'open_food_facts',
    buildUrl: (barcode) =>
      `https://world.openfoodfacts.org/api/v2/product/${encodeURIComponent(barcode)}.json`,
  },
  {
    source: 'Open Beauty Facts',
    sourceType: 'open_beauty_facts',
    buildUrl: (barcode) =>
      `https://world.openbeautyfacts.org/api/v2/product/${encodeURIComponent(barcode)}.json`,
  },
  {
    source: 'Open Products Facts',
    sourceType: 'open_products_facts',
    buildUrl: (barcode) =>
      `https://world.openproductsfacts.org/api/v2/product/${encodeURIComponent(barcode)}.json`,
  },
];

function stripLangPrefix(tag: string): string {
  return tag
    .replace(/^[a-z]{2,3}:/i, '')
    .replace(/-/g, ' ')
    .trim();
}

function toNumberOrNull(val: unknown): number | null {
  if (val === undefined || val === null || val === '') return null;
  const num = Number(val);
  return Number.isFinite(num) ? num : null;
}

function extractNutriments(raw: Record<string, number | string> | undefined): ProductNutriments {
  const n = raw || {};
  return {
    energyKcal: toNumberOrNull(n['energy-kcal_100g'] ?? n['energy-kcal_value'] ?? n['energy-kcal']),
    fat: toNumberOrNull(n['fat_100g'] ?? n['fat_value'] ?? n['fat']),
    saturatedFat: toNumberOrNull(
      n['saturated-fat_100g'] ?? n['saturated-fat_value'] ?? n['saturated-fat']
    ),
    sugars: toNumberOrNull(n['sugars_100g'] ?? n['sugars_value'] ?? n['sugars']),
    salt: toNumberOrNull(n['salt_100g'] ?? n['salt_value'] ?? n['salt']),
    proteins: toNumberOrNull(n['proteins_100g'] ?? n['proteins_value'] ?? n['proteins']),
    fiber: toNumberOrNull(n['fiber_100g'] ?? n['fiber_value'] ?? n['fiber']),
  };
}

function normalizeIngredientsList(p: OpenFactsRawProduct, ingredientsText: string): string[] {
  if (ingredientsText && ingredientsText !== 'Not listed') {
    const split = ingredientsText
      .split(/,|;/)
      .map((s) => s.replace(/\s+/g, ' ').trim())
      .filter((s) => s.length > 0 && s.length < 140);
    if (split.length > 0) return split;
  }

  if (Array.isArray(p.ingredients) && p.ingredients.length > 0) {
    return p.ingredients
      .map((item) => (item.text || (item.id ? stripLangPrefix(item.id) : '')).trim())
      .filter(Boolean);
  }

  return [];
}

function normalizeCategories(p: OpenFactsRawProduct): string[] {
  if (Array.isArray(p.categories_tags) && p.categories_tags.length > 0) {
    return p.categories_tags.map(stripLangPrefix).filter(Boolean);
  }
  if (p.categories) {
    return p.categories
      .split(',')
      .map((c) => c.trim())
      .filter(Boolean);
  }
  return [];
}

function normalizeAllergens(p: OpenFactsRawProduct): string[] {
  if (Array.isArray(p.allergens_tags) && p.allergens_tags.length > 0) {
    return Array.from(new Set(p.allergens_tags.map(stripLangPrefix).filter(Boolean)));
  }
  if (p.allergens) {
    return Array.from(
      new Set(
        p.allergens
          .split(',')
          .map(stripLangPrefix)
          .filter(Boolean)
      )
    );
  }
  return [];
}

function normalizeAdditives(p: OpenFactsRawProduct): string[] {
  if (Array.isArray(p.additives_tags) && p.additives_tags.length > 0) {
    return Array.from(
      new Set(p.additives_tags.map((t) => stripLangPrefix(t).toUpperCase()).filter(Boolean))
    );
  }
  return [];
}

function inferProductCategory(
  sourceType: ProductSourceType,
  categories: string[]
): ProductCategory {
  if (sourceType === 'open_beauty_facts') return 'cosmetic';
  const cosmeticKeywords = [
    'cosmetic',
    'beauty',
    'shampoo',
    'soap',
    'skin',
    'cream',
    'lotion',
    'hygiene',
    'hair',
    'cleanser',
    'toothpaste',
    'deodorant',
  ];
  const isCosmetic = categories.some((cat) =>
    cosmeticKeywords.some((kw) => cat.toLowerCase().includes(kw))
  );
  return isCosmetic ? 'cosmetic' : 'food';
}

export function mapOpenFactsProductToAnalysis(
  p: OpenFactsRawProduct,
  barcode: string,
  source: Exclude<ProductLookupSource, 'SafeScan Demo'>,
  sourceType: Exclude<ProductSourceType, 'curated_demo' | 'fastapi_backend'>
): ProductAnalysis {
  const categories = normalizeCategories(p);
  const category = inferProductCategory(sourceType, categories);
  const isCosmetic = category === 'cosmetic';

  const name = (p.product_name || p.product_name_en || '').trim() || `Product ${barcode}`;
  const brand = (p.brands || '').trim() || 'Brand Unspecified';
  const quantity = (p.quantity || '').trim();

  const image =
    p.image_front_url ||
    p.image_url ||
    p.image_front_small_url ||
    (isCosmetic
      ? 'https://images.unsplash.com/photo-1535585209827-a15fcdbc4c2d?auto=format&fit=crop&w=800&q=80'
      : 'https://images.unsplash.com/photo-1546069901-ba9599a7e63c?auto=format&fit=crop&w=800&q=80');

  const rawIngredientsText = (p.ingredients_text_en || p.ingredients_text || '').trim();
  const ingredientsText = rawIngredientsText || 'Not listed';
  const ingredientsList = normalizeIngredientsList(p, ingredientsText);

  const allergens = normalizeAllergens(p);
  const additives = normalizeAdditives(p);

  const rawNutri = (p.nutriscore_grade || '').trim().toUpperCase();
  const validNutriGrade = ['A', 'B', 'C', 'D', 'E'].includes(rawNutri)
    ? (rawNutri as NutriScoreGrade)
    : undefined;
  const nutriscore = validNutriGrade || 'N/A';

  const rawEco = (p.ecoscore_grade || '').trim().toUpperCase();
  const ecoscore = ['A', 'B', 'C', 'D', 'E'].includes(rawEco) ? rawEco : 'N/A';

  const novaGroup: number | string =
    typeof p.nova_group === 'number' && p.nova_group >= 1 && p.nova_group <= 4
      ? p.nova_group
      : 'N/A';

  const nutriments = extractNutriments(p.nutriments);

  const safety = analyzeProductSafety({
    name,
    brand,
    category,
    ingredientsText,
    ingredientsList,
    allergens,
    additives,
    nutriscore,
    novaGroup,
    nutriments,
  });

  // Derive Nutri-Score fallback only for display compatibility on food gauges when OFF omits it
  const derivedNutriScore: NutriScoreGrade | undefined = isCosmetic
    ? undefined
    : validNutriGrade ||
      (safety.score >= 75
        ? 'A'
        : safety.score >= 55
        ? 'B'
        : safety.score >= 40
        ? 'C'
        : safety.score >= 25
        ? 'D'
        : 'E');

  const netQuantity = quantity || 'Declared on package';
  const manufacturerName = p.manufacturing_places || brand;
  const expiryDate = p.expiration_date || 'Verify on carton';
  const compliant = Boolean(quantity || brand !== 'Brand Unspecified');

  const missingFields: string[] = [];
  if (!quantity) missingFields.push('Net Quantity on principal display');
  if (!p.expiration_date && isCosmetic) missingFields.push('Best Before / Expiry Date');

  const { subCategory, alternatives } = getStrictCategoryAlternatives({
    productName: name,
    brand,
    category: isCosmetic ? 'cosmetic' : 'food',
    categories,
    ingredientsText,
    currentScore: safety.score,
  });

  return {
    id: `live-${sourceType}-${barcode}`,
    source,
    sourceType,
    barcode,
    name,
    brand,
    quantity,
    category,
    subCategory,
    canonicalCategory: subCategory,
    categories,
    score: safety.score,
    ratingTier: safety.ratingTier,
    ratingLabel: safety.ratingLabel,
    nutriScore: derivedNutriScore,
    nutriscore,
    novaGroup,
    ecoscore,
    safetyScore: safety.safetyScore,
    summary: safety.summary,
    image,
    imageUrl: image,
    ingredientsText,
    ingredientsList,
    allergens,
    additives,
    flaggedIngredients: safety.flaggedIngredients,
    positivePoints: safety.positivePoints,
    negativePoints: safety.negativePoints,
    legalMetrology: {
      compliant,
      mrp: 'Check Physical Pack (MRP incl. taxes)',
      netQuantity,
      expiryDate,
      manufacturerName,
      countryOfOrigin: p.countries || 'Global / India',
      missingFields,
      complianceScore: compliant ? 90 : 45,
      notes: compliant
        ? `Live metadata retrieved from ${source}. Verify physical MRP & expiry declarations per PCR 2011.`
        : `Incomplete packaging metadata in ${source}; verify physical declarations under Rule 6 of PCR 2011.`,
    },
    alternatives,
    scannedAt: new Date().toISOString(),
    packVerified: compliant,
    nutriments,
    needsInfo: safety.needsInfo,
    scoreBreakdown: safety.scoreBreakdown,
  };
}

function mapServerlessSource(rawSource?: string): {
  source: ProductLookupSource;
  sourceType: ProductSourceType;
} {
  if (rawSource === 'Open Food Facts') {
    return { source: 'Open Food Facts', sourceType: 'open_food_facts' };
  }
  if (rawSource === 'Open Beauty Facts') {
    return { source: 'Open Beauty Facts', sourceType: 'open_beauty_facts' };
  }
  if (rawSource === 'Open Products Facts') {
    return { source: 'Open Products Facts', sourceType: 'open_products_facts' };
  }
  return { source: 'Web Search Fallback', sourceType: 'web_scraper' };
}

/**
 * Step 3 Waterfall Fallback: Queries Vercel serverless `/api/scrape-product`
 */
export async function fetchServerlessProductFallback(params: {
  barcode?: string;
  name?: string;
}): Promise<ProductAnalysis | null> {
  const qs = new URLSearchParams();
  if (params.barcode) qs.set('barcode', params.barcode);
  if (params.name) qs.set('name', params.name);

  if (!qs.toString()) return null;

  try {
    const res = await fetch(`/api/scrape-product?${qs.toString()}`);
    if (!res.ok) return null;

    const contentType = res.headers.get('content-type') || '';
    if (!contentType.includes('application/json')) return null;

    const payload = (await res.json()) as {
      found?: boolean;
      source?: string;
      product?: OpenFactsRawProduct;
    };

    if (!payload || !payload.found || !payload.product) {
      return null;
    }

    const { source, sourceType } = mapServerlessSource(payload.source);
    const code = payload.product.code || params.barcode || `web-${Date.now()}`;
    const mapped = mapOpenFactsProductToAnalysis(
      payload.product,
      code,
      source as Exclude<ProductLookupSource, 'SafeScan Demo'>,
      sourceType as Exclude<ProductSourceType, 'curated_demo' | 'fastapi_backend'>
    );
    return mapped;
  } catch {
    return null;
  }
}

/**
 * Multi-Source Lookup Waterfall:
 * 1. Instant local popularProducts catalog (0ms)
 * 2. Direct client-side Open Food Facts, Open Beauty Facts, Open Products Facts (Promise.allSettled)
 * 3. Serverless `/api/scrape-product` fallback (if not found or ingredients missing)
 */
export async function lookupProductByBarcode(
  barcode: string
): Promise<ProductAnalysis | null> {
  const cleanBarcode = barcode.trim();
  if (!cleanBarcode) return null;

  // 1. Local catalog (0ms)
  const localMatch = popularProducts.find(
    (p) => p.barcode === cleanBarcode || p.barcode === cleanBarcode.replace(/^0+/, '')
  );
  if (localMatch) {
    return localMatch;
  }

  // 2. Parallel Open Facts client lookup
  const requests = LOOKUP_SOURCES.map(async (cfg) => {
    const response = await fetch(cfg.buildUrl(cleanBarcode));
    if (!response.ok) {
      return null;
    }
    const data = (await response.json()) as {
      status?: number;
      product?: OpenFactsRawProduct;
    };
    if (data && data.status === 1 && data.product) {
      return {
        cfg,
        product: data.product,
      };
    }
    return null;
  });

  const settled = await Promise.allSettled(requests);

  let clientMatch: ProductAnalysis | null = null;
  for (const result of settled) {
    if (result.status === 'fulfilled' && result.value) {
      const { cfg, product } = result.value;
      const candidate = mapOpenFactsProductToAnalysis(
        product,
        cleanBarcode,
        cfg.source,
        cfg.sourceType
      );
      if (candidate.ingredientsText && candidate.ingredientsText !== 'Not listed') {
        return candidate;
      }
      if (!clientMatch) {
        clientMatch = candidate;
      }
    }
  }

  // 3. Serverless scraper fallback if missing or lacking ingredients
  const scrapedMatch = await fetchServerlessProductFallback({
    barcode: cleanBarcode,
    name: clientMatch?.name,
  });

  if (scrapedMatch) {
    if (clientMatch && (!scrapedMatch.ingredientsText || scrapedMatch.ingredientsText === 'Not listed')) {
      return clientMatch;
    }
    return scrapedMatch;
  }

  return clientMatch;
}

export interface OpenFactsSearchResultItem {
  code: string;
  product_name: string;
  brand: string;
  imageUrl?: string;
  nutriScore?: NutriScoreGrade;
  category: ProductCategory;
}

const SEARCH_SOURCES: Array<{
  source: Exclude<ProductLookupSource, 'SafeScan Demo' | 'Open Products Facts'>;
  sourceType: Exclude<ProductSourceType, 'curated_demo' | 'fastapi_backend' | 'open_products_facts'>;
  buildSearchUrl: (query: string) => string;
}> = [
  {
    source: 'Open Food Facts',
    sourceType: 'open_food_facts',
    buildSearchUrl: (query) =>
      `https://world.openfoodfacts.org/cgi/search.pl?search_terms=${encodeURIComponent(
        query
      )}&search_simple=1&action=process&json=1&page_size=6`,
  },
  {
    source: 'Open Beauty Facts',
    sourceType: 'open_beauty_facts',
    buildSearchUrl: (query) =>
      `https://world.openbeautyfacts.org/cgi/search.pl?search_terms=${encodeURIComponent(
        query
      )}&search_simple=1&action=process&json=1&page_size=6`,
  },
];

/**
 * Synchronous 0ms lookup against local popularProducts catalog for instant autocomplete.
 */
export function searchPopularProducts(query: string): ProductAnalysis[] {
  const clean = query.trim().toLowerCase();
  if (clean.length < 2) return [];

  return popularProducts.filter(
    (p) =>
      p.name.toLowerCase().includes(clean) ||
      p.brand.toLowerCase().includes(clean) ||
      p.category.toLowerCase().includes(clean) ||
      (p.barcode && p.barcode.includes(clean))
  );
}

/**
 * Search products by name across Open Food Facts and Open Beauty Facts in parallel
 * using Promise.allSettled, deduplicate by barcode, and normalize into ProductAnalysis.
 */
export async function searchProductsByName(
  query: string
): Promise<ProductAnalysis[]> {
  const cleanQuery = query.trim();
  if (!cleanQuery) return [];

  const requests = SEARCH_SOURCES.map(async (cfg) => {
    const response = await fetch(cfg.buildSearchUrl(cleanQuery));
    if (!response.ok) {
      return [];
    }
    const data = (await response.json()) as { products?: OpenFactsRawProduct[] };
    const products = Array.isArray(data.products) ? data.products : [];

    return products
      .filter((p): p is OpenFactsRawProduct & { code: string } =>
        Boolean(p.code && (p.product_name || p.product_name_en))
      )
      .map((p) =>
        mapOpenFactsProductToAnalysis(p, String(p.code).trim(), cfg.source, cfg.sourceType)
      );
  });

  const settled = await Promise.allSettled(requests);
  const seenBarcodes = new Set<string>();
  const merged: ProductAnalysis[] = [];

  // Interleave results from food and beauty sources so both categories surface prominently
  const lists: ProductAnalysis[][] = settled.map((res) =>
    res.status === 'fulfilled' && Array.isArray(res.value) ? res.value : []
  );
  const maxLen = Math.max(...lists.map((l) => l.length), 0);

  for (let i = 0; i < maxLen; i++) {
    for (const list of lists) {
      const item = list[i];
      if (!item || !item.barcode) continue;
      if (seenBarcodes.has(item.barcode)) continue;
      seenBarcodes.add(item.barcode);
      merged.push(item);
    }
  }

  return merged.slice(0, 10);
}

/**
 * Search products by name returning lightweight summary items (backwards compatibility)
 */
export async function searchOpenFactsByName(
  query: string
): Promise<OpenFactsSearchResultItem[]> {
  const matches = await searchProductsByName(query);
  return matches.map((m) => ({
    code: m.barcode || m.id,
    product_name: m.name,
    brand: m.brand,
    imageUrl: m.imageUrl,
    nutriScore: m.nutriScore,
    category: m.category,
  }));
}
