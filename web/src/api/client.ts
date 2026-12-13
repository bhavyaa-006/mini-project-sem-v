import axios, { AxiosError, type InternalAxiosRequestConfig } from 'axios';
import {
  mockFoodProduct,
  mockCosmeticProduct,
  mockMaggiNoodles,
  mockTataSalt,
  mockHimalayaNeem,
  mockProducts,
  mockUserProfile,
} from '../mockData';
import type {
  ProductAnalysis,
  ScanHistoryItem,
  UserProfile,
} from '../types/api';
import { downloadAuditReportFile } from '../utils/pdfGenerator';
import {
  lookupProductByBarcode,
  searchOpenFactsByName,
  type OpenFactsSearchResultItem,
} from '../services/productLookup';
import {
  analyzeImageWithAiFallback,
  analyzeTextWithAiFallback,
} from '../services/aiService';

export type { OpenFactsSearchResultItem };
export type OpenFoodFactsSearchResultItem = OpenFactsSearchResultItem;

export interface ScanDashboardStats {
  total: number;
  safe: number;
  attention: number;
  flagged: number;
  needsInfo: number;
}

const HISTORY_STORAGE_KEY = 'safescan_history';
const HISTORY_MIGRATION_KEY = 'safescan_history_migrated_v2';
const PRODUCTS_CACHE_KEY = 'safescan_products_cache';
const PROFILE_STORAGE_KEY = 'safescan_user_profile';

const LEGACY_SEED_IDS = new Set([
  'hist-001',
  'hist-002',
  'hist-003',
  'hist-004',
  'hist-005',
  'hist-006',
  'hist-007',
]);

function isLegacyDummyHistoryItem(item: Partial<ScanHistoryItem>): boolean {
  if (!item || typeof item !== 'object') return true;
  if (item.id && LEGACY_SEED_IDS.has(item.id)) return true;
  const nameLower = String(item.productName || '').trim().toLowerCase();
  if (
    !nameLower ||
    nameLower === 'unknown product' ||
    nameLower === 'unknown' ||
    nameLower === 'vaporrub' ||
    nameLower === 'vicks vaporrub'
  ) {
    return true;
  }
  return false;
}

/**
 * One-time boot migration that removes legacy hardcoded seed / dummy records
 * from localStorage without wiping genuine real scans.
 */
export function runHistoryBootMigration(): void {
  if (typeof window === 'undefined' || typeof localStorage === 'undefined') return;
  try {
    if (localStorage.getItem(HISTORY_MIGRATION_KEY) === '1') return;

    const raw = localStorage.getItem(HISTORY_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        const cleaned = parsed.filter((item) => !isLegacyDummyHistoryItem(item));
        localStorage.setItem(HISTORY_STORAGE_KEY, JSON.stringify(cleaned));
      } else {
        localStorage.setItem(HISTORY_STORAGE_KEY, JSON.stringify([]));
      }
    }

    const rawCache = localStorage.getItem(PRODUCTS_CACHE_KEY);
    if (rawCache) {
      const parsedCache = JSON.parse(rawCache);
      if (Array.isArray(parsedCache)) {
        const cleanedCache = parsedCache.filter((p) => {
          const n = String(p?.name || '').trim().toLowerCase();
          return n && n !== 'unknown product' && n !== 'unknown' && n !== 'vaporrub';
        });
        localStorage.setItem(PRODUCTS_CACHE_KEY, JSON.stringify(cleanedCache));
      }
    }

    localStorage.setItem(HISTORY_MIGRATION_KEY, '1');
    window.dispatchEvent(new CustomEvent('safescan-history-updated'));
  } catch {
    // Ignore storage errors
  }
}

export const isMockEnabled = (): boolean => true;

/**
 * Kept for backwards compatibility with any external imports
 */
export const apiClient = axios.create({
  baseURL: '',
  headers: {
    'Content-Type': 'application/json',
  },
  timeout: 10000,
});

apiClient.interceptors.request.use(
  (config: InternalAxiosRequestConfig) => {
    const token =
      localStorage.getItem('token') ||
      localStorage.getItem('auth_token') ||
      localStorage.getItem('safescan_token');

    if (token && config.headers) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
  },
  (error: AxiosError) => Promise.reject(error)
);

const delay = (ms: number = 200) =>
  new Promise((resolve) => setTimeout(resolve, ms));

function formatScanTimestamp(isoDate?: string): string {
  try {
    const date = isoDate ? new Date(isoDate) : new Date();
    return date.toLocaleString('en-IN', {
      day: '2-digit',
      month: 'short',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return 'Just now';
  }
}

function getCachedProducts(): ProductAnalysis[] {
  try {
    const raw = localStorage.getItem(PRODUCTS_CACHE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function cacheAnalyzedProduct(product: ProductAnalysis): void {
  try {
    const existing = getCachedProducts().filter(
      (p) => p.id !== product.id && (!product.barcode || p.barcode !== product.barcode)
    );
    const updated = [product, ...existing].slice(0, 25);
    localStorage.setItem(PRODUCTS_CACHE_KEY, JSON.stringify(updated));
  } catch {
    // Ignore storage quota errors
  }
}

/**
 * Read scan history synchronously from localStorage (`safescan_history`).
 * Starts strictly empty ([]) for fresh sessions — zero mock/dummy seed data.
 */
export function getScanHistorySync(): ScanHistoryItem[] {
  runHistoryBootMigration();
  try {
    const raw = localStorage.getItem(HISTORY_STORAGE_KEY);
    if (!raw) {
      return [];
    }
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) {
      return parsed;
    }
  } catch {
    // Fall back to empty list on parse failure
  }
  return [];
}

export function getCachedProductById(productId: string): ProductAnalysis | null {
  const normalized = productId.trim().toLowerCase();
  if (!normalized) return null;

  return (
    getCachedProducts().find(
      (p) => p.id.toLowerCase() === normalized || (p.barcode && p.barcode.toLowerCase() === normalized)
    ) ||
    mockProducts.find(
      (p) => p.id.toLowerCase() === normalized || (p.barcode && p.barcode.toLowerCase() === normalized)
    ) ||
    null
  );
}

/**
 * Reconciles Scan History into exact dashboard counts:
 * Safe (score >= 75), Attention (50..74), Flagged (< 50), Needs Info (unscored)
 */
export function getScanStats(items: ScanHistoryItem[] = getScanHistorySync()): ScanDashboardStats {
  let safe = 0;
  let attention = 0;
  let flagged = 0;
  let needsInfo = 0;

  for (const item of items) {
    if (item.needsInfo) {
      needsInfo += 1;
    } else if (item.score >= 75) {
      safe += 1;
    } else if (item.score >= 50) {
      attention += 1;
    } else {
      flagged += 1;
    }
  }

  return {
    total: items.length,
    safe,
    attention,
    flagged,
    needsInfo,
  };
}

function hasValidCompletedAnalysis(product: ProductAnalysis): boolean {
  const cleanName = (product.name || '').trim().toLowerCase();
  const cleanBrand = (product.brand || '').trim().toLowerCase();

  const hasValidIdentity =
    Boolean(cleanName) &&
    cleanName !== 'unknown product' &&
    cleanName !== 'unknown' &&
    cleanName !== 'scraped product' &&
    cleanName !== 'scanned label' &&
    (!cleanName.startsWith('product ') ||
      (Boolean(cleanBrand) &&
        cleanBrand !== 'brand unspecified' &&
        cleanBrand !== 'unknown brand'));

  const hasAnalyzedIngredients =
    Boolean(product.ingredientsList && product.ingredientsList.length > 0) ||
    Boolean(
      product.ingredientsText &&
        product.ingredientsText !== 'Not listed' &&
        product.ingredientsText.trim().length > 2
    ) ||
    Boolean(product.flaggedIngredients && product.flaggedIngredients.length > 0);

  return hasValidIdentity || hasAnalyzedIngredients;
}

/**
 * Save a valid, completed product analysis to localStorage (`safescan_history`).
 * Deduplicates consecutive/existing identical scans by moving the latest timestamp to the top.
 */
export function saveScanToHistory(product: ProductAnalysis): ScanHistoryItem[] {
  const currentHistory = getScanHistorySync();
  if (!hasValidCompletedAnalysis(product)) {
    return currentHistory;
  }

  cacheAnalyzedProduct(product);
  const newItem: ScanHistoryItem = {
    id: `hist-${product.barcode || product.id}-${Date.now()}`,
    productId: product.id,
    productName: product.name,
    brand: product.brand,
    category: product.category,
    score: product.score,
    ratingTier: product.ratingTier,
    ratingLabel: product.ratingLabel,
    isCompliant: product.legalMetrology?.compliant ?? true,
    flaggedCount: product.flaggedIngredients?.length ?? 0,
    timestamp: formatScanTimestamp(product.scannedAt || new Date().toISOString()),
    thumbnailUrl: product.image || product.imageUrl,
    needsInfo: product.needsInfo,
  };

  const deduplicated = currentHistory.filter((item) => {
    const sameProductId = item.productId === product.id;
    const sameBarcode =
      Boolean(product.barcode) &&
      (item.productId.includes(product.barcode!) || item.id.includes(product.barcode!));
    const sameNameAndBrand =
      item.productName.toLowerCase() === product.name.toLowerCase() &&
      item.brand.toLowerCase() === product.brand.toLowerCase();
    return !sameProductId && !sameBarcode && !sameNameAndBrand;
  });

  const nextHistory = [newItem, ...deduplicated].slice(0, 50);

  try {
    localStorage.setItem(HISTORY_STORAGE_KEY, JSON.stringify(nextHistory));
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('safescan-history-updated'));
    }
  } catch {
    // Ignore storage quota errors
  }

  return nextHistory;
}

/**
 * Remove a single scan item from localStorage (`safescan_history`)
 */
export function deleteScanHistoryItem(historyId: string): ScanHistoryItem[] {
  const current = getScanHistorySync();
  const nextHistory = current.filter((item) => item.id !== historyId);
  try {
    localStorage.setItem(HISTORY_STORAGE_KEY, JSON.stringify(nextHistory));
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('safescan-history-updated'));
    }
  } catch {
    // Ignore storage quota errors
  }
  return nextHistory;
}

/**
 * Clear scan history cleanly in localStorage (`safescan_history`)
 */
export function clearScanHistory(): ScanHistoryItem[] {
  try {
    localStorage.setItem(HISTORY_STORAGE_KEY, JSON.stringify([]));
    localStorage.removeItem(PRODUCTS_CACHE_KEY);
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('safescan-history-updated'));
    }
  } catch {
    // Ignore storage errors
  }
  return [];
}

/**
 * Retrieve product analysis by curated demo ID/keyword or live Open*Facts barcode lookup.
 * Throws a clean error when an unrecognized barcode is not found in any database.
 */
export async function getProductAnalysis(
  queryOrId: string
): Promise<ProductAnalysis> {
  const cleanCode = queryOrId.trim();
  const normalized = cleanCode.toLowerCase();

  // 1. Direct match in curated mock products or cached live scans
  const cachedMatch = getCachedProducts().find(
    (p) => p.id.toLowerCase() === normalized || (p.barcode && p.barcode === cleanCode)
  );
  if (cachedMatch && !/^\d{6,14}$/.test(cleanCode)) {
    return cachedMatch;
  }

  const directCuratedMatch = mockProducts.find(
    (p) =>
      p.id.toLowerCase() === normalized ||
      p.barcode === cleanCode ||
      p.barcode === cleanCode.replace(/^0+/, '')
  );
  if (directCuratedMatch) {
    saveScanToHistory(directCuratedMatch);
    return directCuratedMatch;
  }

  // 2. Sample keyword checks (for quick demo triggers & history links)
  if (
    normalized.includes('shampoo') ||
    normalized.includes('silk') ||
    normalized === 'alt-derma-001'
  ) {
    saveScanToHistory(mockCosmeticProduct);
    return mockCosmeticProduct;
  }
  if (normalized.includes('maggi') || normalized.includes('noodle')) {
    saveScanToHistory(mockMaggiNoodles);
    return mockMaggiNoodles;
  }
  if (normalized.includes('tata salt')) {
    saveScanToHistory(mockTataSalt);
    return mockTataSalt;
  }
  if (normalized.includes('himalaya') || normalized.includes('neem')) {
    saveScanToHistory(mockHimalayaNeem);
    return mockHimalayaNeem;
  }
  if (normalized === 'amul' || normalized === 'milk' || normalized === 'alt-cd-001') {
    saveScanToHistory(mockFoodProduct);
    return mockFoodProduct;
  }

  // 3. Parallel lookup across Open Food Facts, Open Beauty Facts, Open Products Facts & Serverless Fallback
  if (/^\d{6,14}$/.test(cleanCode)) {
    const liveProduct = await lookupProductByBarcode(cleanCode);
    if (liveProduct) {
      // Optional Gemini AI enhancement when retrieved via scraper or lacking full ingredient breakdown
      if (liveProduct.sourceType === 'web_scraper' || liveProduct.needsInfo) {
        const enhanced = await analyzeTextWithAiFallback({
          productName: liveProduct.name,
          rawText:
            liveProduct.ingredientsText && liveProduct.ingredientsText !== 'Not listed'
              ? liveProduct.ingredientsText
              : `${liveProduct.name} by ${liveProduct.brand}`,
          existingProduct: liveProduct,
        });
        if (enhanced) {
          saveScanToHistory(enhanced);
          return enhanced;
        }
      }
      saveScanToHistory(liveProduct);
      return liveProduct;
    }
    throw new Error('Product not found in Open Food Facts or Open Beauty Facts');
  }

  if (cachedMatch) {
    return cachedMatch;
  }

  throw new Error('Product not found in Open Food Facts or Open Beauty Facts');
}

/**
 * Search products by name (Local curated mocks + Open Food Facts Search API)
 */
export async function searchProductsByName(
  query: string
): Promise<OpenFactsSearchResultItem[]> {
  const clean = query.trim().toLowerCase();
  if (!clean) return [];

  const localMatches: OpenFactsSearchResultItem[] = mockProducts
    .filter(
      (p) =>
        p.name.toLowerCase().includes(clean) ||
        p.brand.toLowerCase().includes(clean) ||
        (p.barcode && p.barcode.includes(clean))
    )
    .map((p) => ({
      code: p.barcode || p.id,
      product_name: p.name,
      brand: p.brand,
      imageUrl: p.imageUrl,
      nutriScore: p.nutriScore,
      category: p.category,
    }));

  const remoteMatches = await searchOpenFactsByName(query);

  const seen = new Set<string>();
  const results: OpenFactsSearchResultItem[] = [];

  for (const item of [...localMatches, ...remoteMatches]) {
    if (item.code && !seen.has(item.code)) {
      seen.add(item.code);
      results.push(item);
    }
  }

  return results.slice(0, 8);
}

/**
 * Retrieve all available products (curated + cached live lookups)
 */
export async function getAllProducts(): Promise<ProductAnalysis[]> {
  await delay(100);
  const cached = getCachedProducts();
  const seen = new Set(mockProducts.map((p) => p.id));
  return [...mockProducts, ...cached.filter((p) => !seen.has(p.id))];
}

/**
 * Retrieve user's scan history from localStorage (`safescan_history`)
 */
export async function getScanHistory(): Promise<ScanHistoryItem[]> {
  await delay(100);
  return getScanHistorySync();
}

/**
 * Retrieve current user profile from localStorage (`safescan_user_profile`)
 */
export async function getUserProfile(): Promise<UserProfile> {
  await delay(100);
  try {
    const raw = localStorage.getItem(PROFILE_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as UserProfile;
      if (parsed && parsed.email) {
        return parsed;
      }
    }
  } catch {
    // fallback to default mock profile
  }
  return mockUserProfile;
}

/**
 * Update user preferences or restrictions locally in localStorage
 */
export async function updateUserProfile(
  updates: Partial<UserProfile>
): Promise<UserProfile> {
  await delay(150);
  const current = await getUserProfile();
  const nextProfile: UserProfile = {
    ...current,
    ...updates,
  };
  try {
    localStorage.setItem(PROFILE_STORAGE_KEY, JSON.stringify(nextProfile));
  } catch {
    // ignore
  }
  return nextProfile;
}

/**
 * Analyze an uploaded package image or label photo:
 * Tries Gemini AI (`/api/ai-analyze`) first, gracefully falling back to client-side Tesseract OCR.
 */
export async function analyzePackageImage(
  file: File | Blob,
  onProgress?: (pct: number, statusMessage: string) => void,
  previewUrl?: string
): Promise<ProductAnalysis> {
  const result = await analyzeImageWithAiFallback(file, onProgress, previewUrl);
  saveScanToHistory(result);
  return result;
}

/**
 * Download statutory PDF audit report using standalone client PDF generator
 */
export async function downloadAuditReport(
  scanId: string,
  product?: ProductAnalysis | null
): Promise<void> {
  const fromCache =
    getCachedProducts().find((p) => p.id === scanId || p.barcode === scanId) ||
    mockProducts.find((p) => p.id === scanId || p.barcode === scanId);

  const targetProduct =
    product ||
    fromCache ||
    (scanId.includes('silk') || scanId.includes('cosmetic')
      ? mockCosmeticProduct
      : mockFoodProduct);

  await delay(150);
  downloadAuditReportFile(targetProduct, `SafeScan_Audit_Report_${scanId}.pdf`);
}

/**
 * Standalone client authentication helpers
 */
export async function loginWithToken(
  email: string,
  token: string = 'demo-jwt-safescan-packcheck-token'
): Promise<UserProfile> {
  localStorage.setItem('safescan_token', token);
  localStorage.setItem('token', token);
  const current = await getUserProfile();
  return updateUserProfile({ ...current, email });
}

export function logout(): void {
  localStorage.removeItem('safescan_token');
  localStorage.removeItem('token');
  localStorage.removeItem('auth_token');
}

export function isAuthenticated(): boolean {
  return !!(
    localStorage.getItem('safescan_token') ||
    localStorage.getItem('token') ||
    localStorage.getItem('auth_token')
  );
}

export default apiClient;
