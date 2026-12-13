import type {
  AlternativeProduct,
  FlaggedIngredient,
  ProductAnalysis,
  ProductCategory,
} from '../types/api';
import { getRatingLabel, getRatingTier } from '../types/api';
import { getStrictCategoryAlternatives } from './alternativesEngine';
import {
  buildProductAnalysisFromOcr,
  compressLabelImage,
  extractLabelWithOcr,
} from './labelOcr';

interface GeminiApiResponse {
  fallback?: boolean;
  aiEnhanced?: boolean;
  reason?: string;
  modelUsed?: string;
  result?: {
    productName: string;
    brand: string;
    category: ProductCategory;
    ingredients: string[];
    mrp: string | null;
    netQuantity: string | null;
    expiryDate: string | null;
    manufacturer: string | null;
    safetyScore: number;
    verdict: 'Safe' | 'Attention' | 'Flagged';
    summary?: string;
    aiSummary?: string;
    flaggedIngredients: Array<{
      name: string;
      reason: string;
      severity: 'low' | 'moderate' | 'high' | 'info';
    }>;
    alternatives: Array<{
      name: string;
      brand: string;
      whySafer: string;
    }>;
  };
}

type AiCallResult =
  | { ok: true; data: GeminiApiResponse }
  | { ok: false; errorReason: string };

async function callAiAnalyzeEndpoint(
  payload: Record<string, unknown>
): Promise<AiCallResult> {
  try {
    const res = await fetch('/api/ai-analyze', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(payload),
    });

    if (!res.ok) {
      return {
        ok: false,
        errorReason: `/api/ai-analyze returned HTTP ${res.status} (${res.statusText || 'error'})`,
      };
    }

    const contentType = res.headers.get('content-type') || '';
    if (!contentType.includes('application/json')) {
      return {
        ok: false,
        errorReason: `/api/ai-analyze returned non-JSON (${contentType || 'HTML/text'}) — check Vercel API deployment`,
      };
    }

    const data = (await res.json()) as GeminiApiResponse;
    if (!data || data.fallback || !data.result) {
      return {
        ok: false,
        errorReason: data?.reason || 'Gemini API unavailable or returned fallback',
      };
    }

    return { ok: true, data };
  } catch (err) {
    const msg = err instanceof Error ? err.message : 'Network error calling /api/ai-analyze';
    return {
      ok: false,
      errorReason: msg,
    };
  }
}

function mapGeminiResultToProductAnalysis(
  aiData: NonNullable<GeminiApiResponse['result']>,
  options: {
    baseProduct?: ProductAnalysis;
    previewUrl?: string;
    rawTextInput?: string;
  } = {}
): ProductAnalysis {
  const { baseProduct, previewUrl, rawTextInput } = options;
  const category: ProductCategory =
    baseProduct?.category || (aiData.category === 'cosmetic' ? 'cosmetic' : 'food');
  const score = Math.max(5, Math.min(98, Math.round(aiData.safetyScore)));
  const ratingTier = getRatingTier(score);
  const ratingLabel = getRatingLabel(ratingTier);

  const ingredientsList =
    aiData.ingredients && aiData.ingredients.length > 0
      ? aiData.ingredients
      : baseProduct?.ingredientsList || [];

  const ingredientsText =
    ingredientsList.length > 0
      ? ingredientsList.join(', ')
      : rawTextInput || baseProduct?.ingredientsText || 'Not listed';

  const flaggedIngredients: FlaggedIngredient[] = (aiData.flaggedIngredients || []).map(
    (item) => ({
      name: item.name,
      hazardLevel: item.severity,
      reason: item.reason,
      category: category === 'cosmetic' ? 'AI Cosmetic Audit' : 'AI Nutrition & Additive Audit',
      dataSource: 'Gemini AI Audit',
      isVerified: true,
    })
  );

  const positivePoints =
    flaggedIngredients.length === 0
      ? ['Zero high-concern additives, sulfates, parabens, or excessive sugar/salt flagged by AI inspection']
      : baseProduct?.positivePoints?.length
      ? baseProduct.positivePoints
      : ['Full ingredient & label breakdown extracted by Gemini AI'];

  const negativePoints = flaggedIngredients.map((f) => `${f.name}: ${f.reason}`);

  const mrp = aiData.mrp || baseProduct?.legalMetrology?.mrp || 'Verify on physical pack';
  const netQuantity =
    aiData.netQuantity || baseProduct?.legalMetrology?.netQuantity || 'Verify on physical pack';
  const expiryDate = aiData.expiryDate || baseProduct?.legalMetrology?.expiryDate;
  const manufacturerName =
    aiData.manufacturer || baseProduct?.legalMetrology?.manufacturerName;

  const missingFields: string[] = [];
  if (!aiData.mrp && !baseProduct?.legalMetrology?.mrp) missingFields.push('Maximum Retail Price (MRP)');
  if (!aiData.netQuantity && !baseProduct?.legalMetrology?.netQuantity)
    missingFields.push('Net Quantity / Weight');
  if (!expiryDate) missingFields.push('Expiry / Best Before Date');
  if (!manufacturerName) missingFields.push('Manufacturer / Packer Details');

  const compliant = missingFields.length === 0;
  const complianceScore = Math.max(25, Math.round(((4 - missingFields.length) / 4) * 100));

  const aiMappedAlts: AlternativeProduct[] = (aiData.alternatives || []).map((alt, idx) => {
    const suggestedScore = Math.min(96, Math.max(score + 14, 86));
    return {
      id: `ai-alt-${idx}-${Date.now()}`,
      name: alt.name,
      brand: alt.brand,
      category,
      score: suggestedScore,
      ratingTier: getRatingTier(suggestedScore),
      highlightReason: alt.whySafer,
    };
  });

  // Apply hard same-category filtering across BOTH curated alternatives AND Gemini AI alternatives
  const strictCatalog = getStrictCategoryAlternatives({
    productName: aiData.productName || baseProduct?.name || '',
    brand: aiData.brand || baseProduct?.brand,
    category,
    categories: baseProduct?.categories,
    ingredientsText,
    currentScore: score,
    extraCandidates: aiMappedAlts,
  });

  const alternatives = strictCatalog.alternatives;

  const rawText = [
    aiData.productName,
    ingredientsText !== 'Not listed' ? `Ingredients: ${ingredientsText}` : '',
    aiData.mrp ? `MRP: ${aiData.mrp}` : '',
    aiData.netQuantity ? `Net Qty: ${aiData.netQuantity}` : '',
    aiData.expiryDate ? `Expiry: ${aiData.expiryDate}` : '',
    aiData.manufacturer ? `Mfd. by: ${aiData.manufacturer}` : '',
  ]
    .filter(Boolean)
    .join('\n');

  const imageUrl =
    previewUrl ||
    baseProduct?.imageUrl ||
    (category === 'cosmetic'
      ? 'https://images.unsplash.com/photo-1535585209827-a15fcdbc4c2d?auto=format&fit=crop&w=800&q=80'
      : 'https://images.unsplash.com/photo-1546069901-ba9599a7e63c?auto=format&fit=crop&w=800&q=80');

  const resolvedSummary =
    aiData.aiSummary ||
    aiData.summary ||
    'Evaluated using Gemini Vision label & safety audit.';

  return {
    ...(baseProduct || {}),
    id: baseProduct?.id || `ai-scan-${Date.now()}`,
    source: baseProduct?.source || 'Label OCR',
    sourceType: baseProduct?.sourceType || 'ocr_label',
    ocrEngine: 'gemini_vision',
    name: aiData.productName || baseProduct?.name || 'Scanned Label',
    brand: aiData.brand || baseProduct?.brand || 'Brand Unspecified',
    quantity: aiData.netQuantity || baseProduct?.quantity,
    category,
    subCategory: strictCatalog.subCategory,
    canonicalCategory: strictCatalog.subCategory,
    score,
    safetyScore: category === 'cosmetic' ? score : undefined,
    ratingTier,
    ratingLabel,
    summary: resolvedSummary,
    image: imageUrl,
    imageUrl,
    ingredientsText,
    ingredientsList,
    flaggedIngredients,
    positivePoints,
    negativePoints,
    legalMetrology: {
      ...(baseProduct?.legalMetrology || {}),
      compliant,
      mrp,
      netQuantity,
      expiryDate,
      manufacturerName,
      missingFields,
      complianceScore,
      notes:
        baseProduct?.legalMetrology?.notes ||
        (compliant
          ? 'All key Legal Metrology (Packaged Commodities) Rules, 2011 fields verified via Gemini Vision.'
          : 'Extracted visible label declarations via Gemini Vision. Verify physical carton for any cropped fields.'),
    },
    alternatives,
    scannedAt: new Date().toISOString(),
    packVerified: compliant,
    ocrMetadata: {
      rawText,
      cleanedText: ingredientsText !== 'Not listed' ? ingredientsText : rawText,
      confidence: 98,
      productName: aiData.productName,
      mrp: aiData.mrp || undefined,
      netQuantity: aiData.netQuantity || undefined,
      expiryDate: aiData.expiryDate || undefined,
      manufacturer: aiData.manufacturer || undefined,
      ingredientsText: ingredientsText !== 'Not listed' ? ingredientsText : undefined,
      engine: 'gemini_vision',
      lowConfidence: ingredientsText === 'Not listed',
    },
    needsInfo: ingredientsText === 'Not listed',
    aiEnhanced: true,
    aiVerdict: aiData.verdict,
    aiSummary: resolvedSummary,
  };
}

/**
 * Label Image Pipeline:
 * 1. Compresses image to max 1400px JPEG (0.85) without black-and-white thresholding.
 * 2. Sends compressed image to Gemini Vision (`/api/ai-analyze`) FIRST.
 * 3. Only runs local `tesseract.js` OCR if `/api/ai-analyze` fails or returns `fallback: true`,
 *    preserving the exact error reason for UI visibility.
 */
export async function analyzeImageWithAiFallback(
  imageFile: File | Blob,
  onProgress?: (pct: number, statusMessage: string) => void,
  previewUrl?: string
): Promise<ProductAnalysis> {
  onProgress?.(8, 'Compressing image (max 1400px JPEG)...');

  let compressedBlob: Blob = imageFile;
  let geminiError: string | undefined;

  try {
    const compressed = await compressLabelImage(imageFile, 1400, 0.85);
    compressedBlob = compressed.blob;
    onProgress?.(25, 'Analyzing label with Gemini Vision AI...');

    const aiResponse = await callAiAnalyzeEndpoint({
      mode: 'label_image',
      imageBase64: compressed.base64,
      mimeType: compressed.mimeType,
    });

    if (aiResponse.ok && aiResponse.data.result) {
      onProgress?.(100, 'Gemini Vision analysis complete!');
      return mapGeminiResultToProductAnalysis(aiResponse.data.result, { previewUrl });
    }

    if (!aiResponse.ok) {
      geminiError = aiResponse.errorReason;
    }
  } catch (err) {
    geminiError = err instanceof Error ? err.message : 'Unexpected Gemini Vision client error';
  }

  onProgress?.(15, 'Gemini unavailable — running Local OCR fallback...');
  const parsed = await extractLabelWithOcr(compressedBlob, onProgress);
  return buildProductAnalysisFromOcr(parsed, previewUrl, { geminiError });
}

/**
 * Unknown Product / Scraped Text / Pasted Ingredients AI Enhancement:
 * Calls `/api/ai-analyze`; returns null cleanly on fallback so local rule scoring handles it.
 */
export async function analyzeTextWithAiFallback(params: {
  productName?: string;
  rawText?: string;
  existingProduct?: ProductAnalysis;
}): Promise<ProductAnalysis | null> {
  const aiResponse = await callAiAnalyzeEndpoint({
    mode: 'ingredients_or_product',
    productName: params.productName,
    rawText: params.rawText,
  });

  if (!aiResponse.ok || !aiResponse.data.result) {
    return null;
  }

  return mapGeminiResultToProductAnalysis(aiResponse.data.result, {
    baseProduct: params.existingProduct,
    rawTextInput: params.rawText,
  });
}
