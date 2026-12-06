/**
 * SafeScan / PackCheck AI — API Client
 *
 * Single source of truth for all backend communication.
 * Base URL: VITE_API_BASE_URL env var, defaulting to the Render deployment.
 * All endpoints map 1-to-1 to the FastAPI routes in /backend/app/api/routes/.
 * snake_case backend responses are transformed to camelCase frontend types here.
 */

import axios, { type AxiosError, type InternalAxiosRequestConfig } from 'axios';
import type {
  AuthUser,
  ProductAnalysis,
  ScanHistoryItem,
  UserProfile,
  FlaggedIngredient,
  LegalMetrology,
  AlternativeProduct,
  RatingTier,
  NutriScoreGrade,
} from '../types/api';
import { downloadAuditReportFile } from '../utils/pdfGenerator';

// ---------------------------------------------------------------------------
// Axios instance
// ---------------------------------------------------------------------------

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || 'https://mini-project-sem-v.onrender.com';

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  headers: { 'Content-Type': 'application/json' },
  // 45 s to absorb Render free-tier cold starts
  timeout: 45000,
});

// Attach JWT from localStorage on every request
apiClient.interceptors.request.use(
  (config: InternalAxiosRequestConfig) => {
    const token =
      localStorage.getItem('safescan_token') ||
      localStorage.getItem('token') ||
      localStorage.getItem('auth_token');
    if (token && config.headers) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
  },
  (error: AxiosError) => Promise.reject(error)
);

// ---------------------------------------------------------------------------
// Auth helpers
// ---------------------------------------------------------------------------

export function isAuthenticated(): boolean {
  return !!(
    localStorage.getItem('safescan_token') ||
    localStorage.getItem('token') ||
    localStorage.getItem('auth_token')
  );
}

export function logout(): void {
  localStorage.removeItem('safescan_token');
  localStorage.removeItem('token');
  localStorage.removeItem('auth_token');
  localStorage.removeItem('safescan_user_email');
}

// ---------------------------------------------------------------------------
// Response transformers  (snake_case  →  camelCase)
// ---------------------------------------------------------------------------

// Backend: FlaggedIngredient (snake_case)
interface BackendFlaggedIngredient {
  name: string;
  hazard_level: string;
  reason: string;
  category?: string;
  scientific_details?: string;
  regulatory_status?: string;
  e_number?: string;
  data_source?: string;
  is_verified?: boolean;
}

// Backend: LegalMetrology (snake_case)
interface BackendLegalMetrology {
  compliant: boolean;
  overall_status?: LegalMetrology['overallStatus'];
  mrp?: string;
  net_quantity?: string;
  expiry_date?: string;
  manufacture_date?: string;
  batch_number?: string;
  manufacturer_name?: string;
  manufacturer_address?: string;
  consumer_care_details?: string;
  country_of_origin?: string;
  fssai_license_number?: string;
  missing_fields?: string[];
  missing_required_fields?: string[];
  failed_fields?: string[];
  checks?: Array<{ clause_id: string; title: string; check_status?: 'pass' | 'fail' | 'insufficient_data' | null; reason?: string; confidence?: string; source?: string }>;
  field_confidences?: Record<string, string>;
  field_sources?: Record<string, string>;
  isi_bis_number?: string;
  cdsco_license_number?: string;
  veg_non_veg_mark?: string;
  product_expired?: boolean;
  expiry_warning?: string;
  compliance_score?: number;
  notes?: string;
}

// Backend: AlternativeProduct (snake_case)
interface BackendAlternativeProduct {
  id: string;
  name: string;
  brand: string;
  category: string;
  score?: number | null;
  rating_tier?: string | null;
  highlight_reason: string;
  mrp?: string;
  net_quantity?: string;
  image_url?: string;
  why_better?: string[];
  trade_offs?: string[];
  unverified_fields?: string[];
  price_per_unit?: number;
  price_unit?: string;
  compliance_status?: AlternativeProduct['complianceStatus'];
  sub_category?: string;
  data_source?: string;
}

// Backend: ProductAnalysisResponse (snake_case)
interface BackendProductAnalysis {
  scan_id: string;
  id?: string;
  barcode?: string;
  name?: string;
  brand?: string;
  category?: string;
  score?: number;
  rating_tier?: string;
  rating_label?: string;
  nutri_score?: string;
  safety_score?: number;
  summary: string;
  image_url?: string;
  ingredients_text?: string;
  ingredients_list?: string[];
  flagged_ingredients?: BackendFlaggedIngredient[];
  positive_points?: string[];
  negative_points?: string[];
  legal_metrology: BackendLegalMetrology;
  alternatives?: BackendAlternativeProduct[];
  scanned_at?: string;
  pack_verified?: boolean;
<<<<<<< HEAD
  extraction_path?: ProductAnalysis['extractionPath'];
  extraction_note?: string;
  missing_panels_hint?: string[];
  enrichment_status?: ProductAnalysis['enrichmentStatus'];
  enrichment_note?: string;
  enrichment_candidates?: ProductAnalysis['enrichmentCandidates'];
  enrichment_sources?: string[];
  is_unverified_web_data?: boolean;
  score_source?: ProductAnalysis['scoreSource'];
  field_sources?: Record<string, string>;
  field_provenance?: ProductAnalysis['fieldProvenance'];
=======
  score_status?: 'ok' | 'insufficient_data'; score_source?: string; score_confidence?: string; score_reason?: string;
  missing_score_fields?: string[]; score_factors?: ProductAnalysis['scoreFactors']; score_assumptions?: string[];
  resolution_status?: 'resolved' | 'ambiguous'; candidates?: ProductAnalysis['candidates']; data_source?: string;
  sources?: string[]; field_sources?: Record<string, string>; field_confidences?: Record<string, string>;
  is_unverified_web_result?: boolean; extraction_path?: string; listed_price?: string; listed_price_label?: string;
  alternatives_status?: ProductAnalysis['alternativesStatus']; alternatives_reason?: string;
  product_expired?: boolean; expiry_warning?: string;
>>>>>>> origin/main
}

// Backend: ScanHistoryItem (snake_case)
interface BackendScanHistoryItem {
  id: string;
  product_id?: string;
  product_name?: string;
  brand?: string;
  category?: string;
  score?: number;
  rating_tier?: string;
  rating_label?: string;
  is_compliant: boolean;
  compliance_status?: ScanHistoryItem['complianceStatus'];
  score_status?: ScanHistoryItem['scoreStatus'];
  flagged_count: number;
  timestamp: string;
  thumbnail_url?: string;
}

// Backend: UserProfileResponse (snake_case)
interface BackendUserProfile {
  id: string;
  name: string;
  email: string;
  role: string;
  is_admin?: boolean;
  skin_type?: string;
  dietary_preferences?: string[];
  allergies?: string[];
  ingredient_preferences?: string[];
  scans_count?: number;
  created_at: string;
}

// Backend: TokenResponse
interface BackendTokenResponse {
  access_token: string;
  token_type: string;
  user: {
    id: string;
    name: string;
    email: string;
    role: string;
    is_admin?: boolean;
  };
}

function normalizeRoleAndAdmin(
  rawRole?: string,
  rawIsAdmin?: boolean
): { role: 'user' | 'admin'; is_admin: boolean; isAdmin: boolean } {
  const role: 'user' | 'admin' = rawRole === 'admin' ? 'admin' : 'user';
  const isAdmin = typeof rawIsAdmin === 'boolean' ? rawIsAdmin : role === 'admin';
  return { role, is_admin: isAdmin, isAdmin };
}

function transformFlaggedIngredient(raw: BackendFlaggedIngredient): FlaggedIngredient {
  return {
    name: raw.name,
    hazardLevel: raw.hazard_level as FlaggedIngredient['hazardLevel'],
    reason: raw.reason,
    category: raw.category,
    scientificDetails: raw.scientific_details,
    regulatoryStatus: raw.regulatory_status,
    eNumber: raw.e_number,
    dataSource: raw.data_source,
    isVerified: raw.is_verified,
  };
}

function transformLegalMetrology(raw: BackendLegalMetrology): LegalMetrology {
  return {
    compliant: raw.compliant,
    overallStatus: raw.overall_status ?? (raw.compliant ? 'compliant' : 'insufficient_data'),
    mrp: raw.mrp ?? null,
    netQuantity: raw.net_quantity ?? null,
    expiryDate: raw.expiry_date,
    manufactureDate: raw.manufacture_date,
    batchNumber: raw.batch_number,
    manufacturerName: raw.manufacturer_name,
    manufacturerAddress: raw.manufacturer_address,
    consumerCareDetails: raw.consumer_care_details,
    countryOfOrigin: raw.country_of_origin,
    fssaiLicenseNumber: raw.fssai_license_number,
    missingFields: raw.missing_fields ?? [],
    missingRequiredFields: raw.missing_required_fields ?? raw.missing_fields ?? [],
    failedFields: raw.failed_fields ?? [],
    checks: (raw.checks ?? []).map((item) => ({ clauseId: item.clause_id, title: item.title, checkStatus: item.check_status ?? null, reason: item.reason, confidence: item.confidence, source: item.source })),
    fieldConfidences: raw.field_confidences ?? {}, fieldSources: raw.field_sources ?? {},
    isiBisNumber: raw.isi_bis_number, cdscoLicenseNumber: raw.cdsco_license_number,
    vegNonVegMark: raw.veg_non_veg_mark, productExpired: raw.product_expired,
    expiryWarning: raw.expiry_warning,
    complianceScore: raw.compliance_score,
    notes: raw.notes,
  };
}

function transformAlternative(raw: BackendAlternativeProduct): AlternativeProduct {
  return {
    id: raw.id,
    name: raw.name,
    brand: raw.brand,
    category: raw.category as AlternativeProduct['category'],
    score: raw.score ?? null,
    ratingTier: raw.rating_tier ? raw.rating_tier as RatingTier : null,
    highlightReason: raw.highlight_reason,
    mrp: raw.mrp,
    netQuantity: raw.net_quantity,
    imageUrl: raw.image_url,
    whyBetter: raw.why_better ?? [], tradeOffs: raw.trade_offs ?? [], unverifiedFields: raw.unverified_fields ?? [],
    pricePerUnit: raw.price_per_unit, priceUnit: raw.price_unit, complianceStatus: raw.compliance_status,
    subCategory: raw.sub_category, dataSource: raw.data_source,
  };
}

function transformProductAnalysis(raw: BackendProductAnalysis): ProductAnalysis {
  const score = raw.score ?? null;
  const ratingTier = raw.rating_tier ? raw.rating_tier as RatingTier : null;
  return {
    // Use scan_id as the primary id when product id is absent
    id: raw.id ?? raw.scan_id,
    barcode: raw.barcode,
    name: raw.name ?? 'Unknown Product',
    brand: raw.brand ?? '',
    category: (raw.category ?? 'food') as ProductAnalysis['category'],
    score,
    ratingTier,
    ratingLabel: raw.rating_label ?? (ratingTier ? ratingTier : null),
    nutriScore: raw.nutri_score as NutriScoreGrade | undefined,
    safetyScore: raw.safety_score,
    summary: raw.summary ?? '',
    imageUrl: raw.image_url,
    ingredientsText: raw.ingredients_text,
    ingredientsList: raw.ingredients_list,
    flaggedIngredients: (raw.flagged_ingredients ?? []).map(transformFlaggedIngredient),
    positivePoints: raw.positive_points ?? [],
    negativePoints: raw.negative_points ?? [],
    legalMetrology: transformLegalMetrology(raw.legal_metrology),
    alternatives: (raw.alternatives ?? []).map(transformAlternative),
    scannedAt: raw.scanned_at,
    packVerified: raw.pack_verified,
    extractionPath: raw.extraction_path,
    extractionNote: raw.extraction_note,
    missingPanelsHint: raw.missing_panels_hint,
    enrichmentStatus: raw.enrichment_status,
    enrichmentNote: raw.enrichment_note,
    enrichmentCandidates: raw.enrichment_candidates,
    enrichmentSources: raw.enrichment_sources,
    isUnverifiedWebData: raw.is_unverified_web_data,
    scoreSource: raw.score_source,
    fieldSources: raw.field_sources,
    fieldProvenance: raw.field_provenance,
    // Carry scan_id through so the PDF endpoint can use it
    _scanId: raw.scan_id,
    scoreStatus: raw.score_status ?? (score === null ? 'insufficient_data' : 'ok'), scoreSource: raw.score_source,
    scoreConfidence: raw.score_confidence, scoreReason: raw.score_reason, missingScoreFields: raw.missing_score_fields ?? [],
    scoreFactors: raw.score_factors ?? [], scoreAssumptions: raw.score_assumptions ?? [],
    resolutionStatus: raw.resolution_status ?? 'resolved', candidates: raw.candidates ?? [], dataSource: raw.data_source,
    sources: raw.sources ?? [], fieldSources: raw.field_sources ?? {}, fieldConfidences: raw.field_confidences ?? {},
    isUnverifiedWebResult: raw.is_unverified_web_result ?? false, extractionPath: raw.extraction_path,
    listedPrice: raw.listed_price, listedPriceLabel: raw.listed_price_label,
    alternativesStatus: raw.alternatives_status ?? 'insufficient_data', alternativesReason: raw.alternatives_reason,
  } as ProductAnalysis & { _scanId: string };
}

function transformHistoryItem(raw: BackendScanHistoryItem): ScanHistoryItem {
  return {
    id: raw.id,
    productId: raw.product_id ?? '',
    productName: raw.product_name ?? 'Unknown Product',
    brand: raw.brand ?? '',
    category: (raw.category ?? 'food') as ScanHistoryItem['category'],
    score: raw.score ?? null,
    ratingTier: raw.rating_tier ? raw.rating_tier as RatingTier : null,
    ratingLabel: raw.rating_label ?? null,
    isCompliant: raw.is_compliant,
    complianceStatus: raw.compliance_status ?? (raw.is_compliant ? 'compliant' : 'insufficient_data'),
    scoreStatus: raw.score_status ?? (raw.score == null ? 'insufficient_data' : 'ok'),
    flaggedCount: raw.flagged_count,
    timestamp: raw.timestamp,
    thumbnailUrl: raw.thumbnail_url,
  };
}

function transformUserProfile(raw: BackendUserProfile): UserProfile {
  const { role, is_admin, isAdmin } = normalizeRoleAndAdmin(raw.role, raw.is_admin);
  return {
    id: raw.id,
    name: raw.name,
    email: raw.email,
    role,
    is_admin,
    isAdmin,
    skinType: raw.skin_type,
    dietaryPreferences: raw.dietary_preferences ?? [],
    allergies: raw.allergies ?? [],
    ingredientPreferences: raw.ingredient_preferences ?? [],
    scansCount: raw.scans_count ?? 0,
    createdAt: raw.created_at,
  };
}

// ---------------------------------------------------------------------------
// Auth
// ---------------------------------------------------------------------------

/**
 * POST /api/v1/auth/register
 * Returns the JWT access token and user info.
 */
export async function register(
  name: string,
  email: string,
  password: string
): Promise<{ token: string; profile: UserProfile }> {
  const response = await apiClient.post<BackendTokenResponse>('/api/v1/auth/register', {
    name,
    email,
    password,
  });
  const { access_token, user } = response.data;
  localStorage.setItem('safescan_token', access_token);
  const { role, is_admin, isAdmin } = normalizeRoleAndAdmin(user.role, user.is_admin);
  const profile: UserProfile = {
    id: user.id,
    name: user.name,
    email: user.email,
    role,
    is_admin,
    isAdmin,
    dietaryPreferences: [],
    allergies: [],
    scansCount: 0,
    createdAt: new Date().toISOString(),
  };
  return { token: access_token, profile };
}

/**
 * POST /api/v1/auth/login
 * Persists JWT, returns the UserProfile.
 */
export async function login(
  email: string,
  password: string
): Promise<{ token: string; profile: UserProfile }> {
  const response = await apiClient.post<BackendTokenResponse>('/api/v1/auth/login', {
    email,
    password,
  });
  const { access_token, user } = response.data;
  localStorage.setItem('safescan_token', access_token);
  const { role, is_admin, isAdmin } = normalizeRoleAndAdmin(user.role, user.is_admin);
  const profile: UserProfile = {
    id: user.id,
    name: user.name,
    email: user.email,
    role,
    is_admin,
    isAdmin,
    dietaryPreferences: [],
    allergies: [],
    scansCount: 0,
    createdAt: new Date().toISOString(),
  };
  return { token: access_token, profile };
}

/**
 * GET /api/v1/auth/me
 * Verifies the active JWT against the backend and returns the authenticated user.
 */
export async function getCurrentUser(): Promise<AuthUser> {
  const response = await apiClient.get<BackendTokenResponse['user']>('/api/v1/auth/me');
  const raw = response.data;
  const { role, is_admin, isAdmin } = normalizeRoleAndAdmin(raw.role, raw.is_admin);
  return {
    id: raw.id,
    name: raw.name,
    email: raw.email,
    role,
    is_admin,
    isAdmin,
  };
}

// ---------------------------------------------------------------------------
// Product analysis
// ---------------------------------------------------------------------------

/**
 * POST /api/v1/analyze/
 * Accepts barcode or product_name. Requires authentication.
 * Returns full ProductAnalysis with health scoring and legal metrology.
 */
export async function getProductAnalysis(
  query: string,
  category: 'auto' | 'food' | 'cosmetic' = 'auto',
  candidate?: NonNullable<ProductAnalysis['candidates']>[number]
): Promise<ProductAnalysis> {
  const trimmed = query.trim();
  const isBarcodeQuery = /^\d{8,14}$/.test(trimmed);
  const isNumericQuery = /^\d+$/.test(trimmed);

  const payload = isBarcodeQuery || isNumericQuery
    ? { barcode: trimmed, category }
    : { product_name: trimmed, category, ...(candidate ? { candidate } : {}) };

  const response = await apiClient.post<BackendProductAnalysis>(
    '/api/v1/analyze/',
    payload
  );
  return transformProductAnalysis(response.data);
}

interface BackendProductLookup {
  id: string;
  barcode?: string;
  name?: string;
  brand?: string;
  category?: string;
  health_score?: number;
  nutri_score?: string;
  safety_score?: number;
  ingredients_text?: string;
  image_url?: string;
}

/**
 * GET /api/v1/products/{barcode}
 * Public product lookup by barcode (no auth needed).
 * Returns minimal product data mapped safely into ProductAnalysis shape.
 */
export async function getProductByBarcode(barcode: string): Promise<ProductAnalysis> {
  const response = await apiClient.get<BackendProductLookup>(
    `/api/v1/products/${encodeURIComponent(barcode)}`
  );
  const raw = response.data;
  const score = raw.health_score ?? raw.safety_score ?? null;
  const ratingTier: RatingTier | null = score === null ? null :
    score >= 75 ? 'excellent' : score >= 50 ? 'good' : score >= 25 ? 'mediocre' : 'poor';
  return {
    id: raw.id,
    barcode: raw.barcode,
    name: raw.name ?? 'Unknown Product',
    brand: raw.brand ?? '',
    category: (raw.category === 'cosmetic' || raw.category === 'cosmetics'
      ? 'cosmetic'
      : 'food') as ProductAnalysis['category'],
    score,
    ratingTier,
    ratingLabel: ratingTier,
    nutriScore: raw.nutri_score as NutriScoreGrade | undefined,
    safetyScore: raw.safety_score,
    summary: '',
    imageUrl: raw.image_url,
    ingredientsText: raw.ingredients_text,
    flaggedIngredients: [],
    positivePoints: [],
    negativePoints: [],
    legalMetrology: {
      compliant: false,
      overallStatus: 'insufficient_data',
      mrp: '',
      netQuantity: '',
      missingFields: [],
      missingRequiredFields: [], failedFields: [], checks: [], fieldConfidences: {}, fieldSources: {},
    },
    alternatives: [],
    scoreStatus: score === null ? 'insufficient_data' : 'ok', missingScoreFields: [], scoreFactors: [], scoreAssumptions: [],
    resolutionStatus: 'resolved', candidates: [], sources: [], fieldSources: {}, fieldConfidences: {},
    isUnverifiedWebResult: false, alternativesStatus: 'insufficient_data',
  };
}

// ---------------------------------------------------------------------------
// Image upload / scan
// ---------------------------------------------------------------------------

/**
 * POST /api/v1/scan/upload
 * Sends up to 4 label images for Vision-Direct OCR analysis.
 * Requires authentication.
 */
export async function analyzePackageImage(
  file: File | Blob,
  options?: { scanId?: string; barcode?: string; category?: string }
): Promise<ProductAnalysis> {
  const formData = new FormData();
  formData.append('file', file);
  if (options?.scanId) formData.append('scan_id', options.scanId);
  if (options?.barcode) formData.append('barcode', options.barcode);
  if (options?.category) formData.append('category', options.category);

  const response = await apiClient.post<BackendProductAnalysis>(
    '/api/v1/scan/upload',
    formData,
    { headers: { 'Content-Type': 'multipart/form-data' } }
  );
  return transformProductAnalysis(response.data);
}

// ---------------------------------------------------------------------------
// Scan history
// ---------------------------------------------------------------------------

/**
 * GET /api/v1/history/
 * Returns the authenticated user's scan history.
 */
export async function getScanHistory(page = 1, limit = 20): Promise<{ items: ScanHistoryItem[]; total: number }> {
  const response = await apiClient.get<BackendScanHistoryItem[]>('/api/v1/history/', { params: { page, limit } });
  return { items: response.data.map(transformHistoryItem), total: Number(response.headers['x-total-count'] ?? response.data.length) };
}

/**
 * DELETE /api/v1/history/{scan_id}
 */
export async function deleteScanHistoryItem(scanId: string): Promise<void> {
  await apiClient.delete(`/api/v1/history/${scanId}`);
}

// ---------------------------------------------------------------------------
// User profile
// ---------------------------------------------------------------------------

/**
 * GET /api/v1/user/profile
 * Returns the authenticated user's profile.
 */
export async function getUserProfile(): Promise<UserProfile> {
  const response = await apiClient.get<BackendUserProfile>('/api/v1/user/profile');
  return transformUserProfile(response.data);
}

/**
 * PUT /api/v1/user/profile
 * Updates skin_type, dietary_preferences, allergies, etc.
 */
export async function updateUserProfile(
  updates: Partial<UserProfile>
): Promise<UserProfile> {
  // Transform camelCase → snake_case for the request body
  const payload: Record<string, unknown> = {};
  if (updates.name !== undefined) payload.name = updates.name;
  if (updates.skinType !== undefined) payload.skin_type = updates.skinType;
  if (updates.dietaryPreferences !== undefined)
    payload.dietary_preferences = updates.dietaryPreferences;
  if (updates.allergies !== undefined) payload.allergies = updates.allergies;
  if (updates.ingredientPreferences !== undefined)
    payload.ingredient_preferences = updates.ingredientPreferences;

  const response = await apiClient.put<BackendUserProfile>('/api/v1/user/profile', payload);
  return transformUserProfile(response.data);
}

// ---------------------------------------------------------------------------
// PDF report
// ---------------------------------------------------------------------------

/**
 * GET /report/{scan_id}/pdf
 * Downloads the statutory audit PDF. Requires authentication and a valid scan UUID.
 * Falls back to client-side PDF generation if the scan_id is not a UUID
 * (e.g. when called from the product analysis view before a scan has been persisted).
 */
export async function downloadAuditReport(
  scanId: string,
  product?: ProductAnalysis | null
): Promise<void> {
  // Backend requires a UUID scan_id. Only attempt the live endpoint when we have one.
  const isUUID =
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(scanId);

  if (isUUID) {
    try {
      const response = await apiClient.get(`/report/${encodeURIComponent(scanId)}/pdf`, {
        responseType: 'blob',
      });
      const url = URL.createObjectURL(response.data as Blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `SafeScan_Audit_Report_${scanId}.pdf`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
      return;
    } catch (err) {
      console.warn(
        `[SafeScan] Live PDF fetch failed for scan "${scanId}"; generating client-side PDF:`,
        err
      );
    }
  }

  // Client-side fallback using the product data already in the UI
  if (product) {
    downloadAuditReportFile(product, `SafeScan_Audit_Report_${scanId}.pdf`);
  } else {
    throw new Error('No product data available for PDF generation');
  }
}

export default apiClient;
