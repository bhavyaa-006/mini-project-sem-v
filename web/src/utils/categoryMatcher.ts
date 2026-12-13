import type { AlternativeProduct, ProductCategory } from '../types/api';

export type CanonicalProductCategory =
  | 'instant_noodles'
  | 'spreads_jams'
  | 'biscuits_cookies'
  | 'chips_namkeen'
  | 'chocolates_confectionery'
  | 'beverages_juices'
  | 'face_wash_cleanser'
  | 'shampoo_haircare'
  | 'soap_bodywash'
  | 'moisturizer_sunscreen'
  | 'lip_care'
  | 'dairy_milk'
  | 'salt'
  | 'breakfast_cereal'
  | 'unknown';

interface CategoryRule {
  canonicalCategory: Exclude<CanonicalProductCategory, 'unknown'>;
  keywords: string[];
}

/**
 * Deterministic keyword rules ordered from most-specific to broader sub-categories
 * so cross-category leaks cannot happen.
 */
const CANONICAL_CATEGORY_RULES: CategoryRule[] = [
  {
    canonicalCategory: 'instant_noodles',
    keywords: [
      'instant noodles',
      'noodles',
      'noodle',
      'ramen',
      'vermicelli',
      'pasta',
      'maggi',
      'yippee',
      'top ramen',
    ],
  },
  {
    canonicalCategory: 'spreads_jams',
    keywords: [
      'hazelnut spread',
      'chocolate spread',
      'nut spread',
      'spread',
      'nutella',
      'peanut butter',
      'almond butter',
      'jam',
      'marmalade',
      'mayonnaise',
      'mayo',
    ],
  },
  {
    canonicalCategory: 'biscuits_cookies',
    keywords: [
      'biscuit',
      'biscuits',
      'cookie',
      'cookies',
      'rusk',
      'cracker',
      'crackers',
      'oreo',
      'parle',
      'bourbon',
      'digestive',
    ],
  },
  {
    canonicalCategory: 'chips_namkeen',
    keywords: [
      'potato chips',
      'chips',
      'wafers',
      'crisps',
      'nachos',
      'namkeen',
      'bhujia',
      'kurkure',
      'lays',
    ],
  },
  {
    canonicalCategory: 'chocolates_confectionery',
    keywords: [
      'wafer bar',
      'chocolate bar',
      'dark chocolate',
      'milk chocolate',
      'chocolate',
      'toffee',
      'candy',
      'caramel',
      'eclairs',
      'confectionery',
    ],
  },
  {
    canonicalCategory: 'beverages_juices',
    keywords: [
      'energy drink',
      'fruit juice',
      'coconut water',
      'soft drink',
      'juice',
      'drink',
      'soda',
      'cola',
      'iced tea',
      'tea',
      'coffee',
      'nectar',
    ],
  },
  {
    canonicalCategory: 'face_wash_cleanser',
    keywords: [
      'face wash',
      'facial cleanser',
      'face cleanser',
      'cleansing gel',
      'cleanser',
      'micellar',
      'face scrub',
      'scrub',
    ],
  },
  {
    canonicalCategory: 'shampoo_haircare',
    keywords: [
      'shampoo',
      'conditioner',
      'hair oil',
      'hair serum',
      'scalp',
      'haircare',
    ],
  },
  {
    canonicalCategory: 'soap_bodywash',
    keywords: [
      'body wash',
      'shower gel',
      'handwash',
      'hand wash',
      'bathing bar',
      'soap',
    ],
  },
  {
    canonicalCategory: 'lip_care',
    keywords: [
      'lip balm',
      'lipstick',
      'lip gloss',
      'lip defense',
      'petroleum jelly',
      'lip care',
    ],
  },
  {
    canonicalCategory: 'moisturizer_sunscreen',
    keywords: [
      'moisturizer',
      'moisturiser',
      'sunscreen',
      'spf',
      'lotion',
      'face cream',
      'body cream',
      'cream',
      'gel',
    ],
  },
  {
    canonicalCategory: 'dairy_milk',
    keywords: [
      'toned milk',
      'cow milk',
      'pasteurised milk',
      'whole milk',
      'amul taaza',
    ],
  },
  {
    canonicalCategory: 'salt',
    keywords: [
      'iodised salt',
      'rock salt',
      'table salt',
      'common salt',
      'tata salt',
    ],
  },
  {
    canonicalCategory: 'breakfast_cereal',
    keywords: [
      'rolled oats',
      'oats',
      'muesli',
      'cornflakes',
      'granola',
    ],
  },
];

function containsKeyword(haystack: string, keyword: string): boolean {
  const escaped = keyword.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  // Match word boundaries to prevent false positives (e.g., "bar" inside "paraben")
  const regex = new RegExp(`\\b${escaped}\\b`, 'i');
  return regex.test(haystack);
}

/**
 * Classifies a product or candidate alternative into a strict canonical category.
 * Returns 'unknown' when no clear category applies.
 */
export function classifyCanonicalCategory(input: {
  name?: string;
  categories?: string[];
  ingredientsText?: string;
  category?: ProductCategory;
}): CanonicalProductCategory {
  const nameAndCats = `${input.name || ''} ${(input.categories || []).join(' ')}`.toLowerCase();
  const fullHaystack = `${nameAndCats} ${(input.ingredientsText || '').slice(0, 220)}`.toLowerCase();

  // Check product name + declared categories first so ingredient words (like "milk" or "palm oil" or "chocolate")
  // don't override what the actual product is (e.g., Oreo biscuit vs Chocolate bar vs Nutella spread).
  for (const rule of CANONICAL_CATEGORY_RULES) {
    if (rule.keywords.some((kw) => containsKeyword(nameAndCats, kw))) {
      return rule.canonicalCategory;
    }
  }

  for (const rule of CANONICAL_CATEGORY_RULES) {
    if (rule.keywords.some((kw) => containsKeyword(fullHaystack, kw))) {
      return rule.canonicalCategory;
    }
  }

  return 'unknown';
}

export interface StrictlyTypedAlternative extends AlternativeProduct {
  canonicalCategory: Exclude<CanonicalProductCategory, 'unknown'>;
  safetyScore: number;
}

/**
 * Hard Filtering Rule (applies to BOTH curated alternatives AND Gemini AI alternatives):
 * 1. Scanned product MUST resolve to a non-'unknown' canonicalCategory.
 * 2. Every candidate MUST resolve to the EXACT same canonicalCategory.
 * 3. Every candidate MUST have candidate.score > scannedScore.
 * 4. Returns [] if zero items satisfy all conditions.
 */
export function filterStrictSameCategoryAlternatives(
  scanned: {
    name: string;
    score: number;
    category: ProductCategory;
    canonicalCategory?: CanonicalProductCategory;
    categories?: string[];
    ingredientsText?: string;
  },
  candidates: Array<AlternativeProduct & { canonicalCategory?: CanonicalProductCategory; safetyScore?: number }>
): {
  canonicalCategory: CanonicalProductCategory;
  alternatives: AlternativeProduct[];
} {
  const resolvedCategory =
    scanned.canonicalCategory && scanned.canonicalCategory !== 'unknown'
      ? scanned.canonicalCategory
      : classifyCanonicalCategory({
          name: scanned.name,
          categories: scanned.categories,
          ingredientsText: scanned.ingredientsText,
          category: scanned.category,
        });

  if (resolvedCategory === 'unknown') {
    return { canonicalCategory: 'unknown', alternatives: [] };
  }

  const lowerScannedName = scanned.name.toLowerCase().trim();
  const seenNames = new Set<string>();

  const filtered = candidates.filter((candidate) => {
    const candCat =
      candidate.canonicalCategory ||
      classifyCanonicalCategory({
        name: `${candidate.brand} ${candidate.name}`,
        ingredientsText: candidate.highlightReason,
        category: candidate.category,
      });

    if (candCat === 'unknown' || candCat !== resolvedCategory) {
      return false;
    }

    const candScore =
      typeof candidate.safetyScore === 'number' ? candidate.safetyScore : candidate.score;
    if (candScore <= scanned.score) {
      return false;
    }

    const normalizedCandName = candidate.name.toLowerCase().trim();
    if (lowerScannedName.includes(normalizedCandName) || seenNames.has(normalizedCandName)) {
      return false;
    }
    seenNames.add(normalizedCandName);
    return true;
  });

  return {
    canonicalCategory: resolvedCategory,
    alternatives: filtered,
  };
}
