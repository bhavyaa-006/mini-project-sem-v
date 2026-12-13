import type { AlternativeProduct, ProductCategory } from '../types/api';
import { SAFER_ALTERNATIVES_CATALOG } from '../data/saferAlternatives';
import {
  classifyCanonicalCategory,
  filterStrictSameCategoryAlternatives,
  type CanonicalProductCategory,
} from '../utils/categoryMatcher';

export type ProductSubCategory = CanonicalProductCategory;

export function inferProductSubCategory(
  name: string,
  categories: string[] = [],
  ingredientsText: string = '',
  category: ProductCategory = 'food'
): CanonicalProductCategory {
  return classifyCanonicalCategory({
    name,
    categories,
    ingredientsText,
    category,
  });
}

/**
 * Strict Category-Matched Alternatives Engine:
 * Classifies scanned product into a CanonicalProductCategory and returns ONLY
 * verified alternatives from the EXACT same category with strictly higher safetyScore.
 */
export function getStrictCategoryAlternatives(params: {
  productName: string;
  brand?: string;
  category: ProductCategory;
  subCategory?: CanonicalProductCategory;
  categories?: string[];
  ingredientsText?: string;
  currentScore: number;
  extraCandidates?: AlternativeProduct[];
}): { subCategory: CanonicalProductCategory; alternatives: AlternativeProduct[] } {
  const candidates = [
    ...SAFER_ALTERNATIVES_CATALOG,
    ...(params.extraCandidates || []),
  ];

  const { canonicalCategory, alternatives } = filterStrictSameCategoryAlternatives(
    {
      name: params.productName,
      score: params.currentScore,
      category: params.category,
      canonicalCategory: params.subCategory,
      categories: params.categories,
      ingredientsText: params.ingredientsText,
    },
    candidates
  );

  return {
    subCategory: canonicalCategory,
    alternatives,
  };
}
