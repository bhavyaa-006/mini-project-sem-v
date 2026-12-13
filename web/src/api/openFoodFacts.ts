import type { ProductAnalysis } from '../types/api';
import {
  lookupProductByBarcode,
  searchOpenFactsByName,
  type OpenFactsSearchResultItem,
} from '../services/productLookup';

export type OpenFoodFactsSearchResultItem = OpenFactsSearchResultItem;

export async function fetchLiveProduct(
  barcode: string
): Promise<ProductAnalysis | null> {
  return lookupProductByBarcode(barcode);
}

export async function searchOpenFoodFactsByName(
  query: string
): Promise<OpenFoodFactsSearchResultItem[]> {
  return searchOpenFactsByName(query);
}
