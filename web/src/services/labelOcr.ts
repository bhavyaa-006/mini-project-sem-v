import Tesseract from 'tesseract.js';
import type {
  OcrExtractedMetadata,
  ProductAnalysis,
  ProductCategory,
} from '../types/api';
import { analyzeIngredients } from './safetyAnalyzer';
import { getStrictCategoryAlternatives } from './alternativesEngine';

export interface ParsedOcrLabel {
  rawText: string;
  cleanedText: string;
  confidence?: number;
  lowConfidence: boolean;
  productName: string;
  brand: string;
  category: ProductCategory;
  ingredientsText: string;
  mrp?: string;
  netQuantity?: string;
  expiryDate?: string;
  manufactureDate?: string;
  batchNumber?: string;
  manufacturer?: string;
  fssaiLicense?: string;
}

const HEADER_SKIP_REGEX =
  /^(ingredients?|composition|contains|nutrition(?:al)?(?:\s+facts|\s+info(?:rmation)?)?|mrp|max\.?\s*retail|net\s*(?:wt|weight|qty|quantity|vol)|batch|lot|mfg|mfd|exp|expiry|best\s*before|use\s*by|fssai|marketed\s*by|manufactured\s*by|packed\s*by|keep\s|store\s|caution|warning|directions|how\s+to\s+use|customer\s*care|toll\s*free|www\.|http)/i;

function loadImageElement(file: File | Blob): Promise<{ img: HTMLImageElement; objectUrl: string }> {
  return new Promise((resolve, reject) => {
    const objectUrl = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => resolve({ img, objectUrl });
    img.onerror = () => {
      URL.revokeObjectURL(objectUrl);
      reject(new Error('Unable to decode image'));
    };
    img.src = objectUrl;
  });
}

function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = typeof reader.result === 'string' ? reader.result : '';
      resolve(result.replace(/^data:[^;]+;base64,/, ''));
    };
    reader.onerror = () => reject(new Error('Failed to encode blob'));
    reader.readAsDataURL(blob);
  });
}

/**
 * Resizes/compresses an uploaded label photo to max 1400px width (JPEG 0.85)
 * without black-and-white thresholding, staying well below Vercel's 4.5MB serverless limit.
 */
export async function compressLabelImage(
  file: File | Blob,
  maxWidth: number = 1400,
  quality: number = 0.85
): Promise<{ base64: string; mimeType: string; blob: Blob }> {
  if (typeof document === 'undefined') {
    const base64 = await blobToBase64(file);
    return { base64, mimeType: file.type || 'image/jpeg', blob: file };
  }

  let objectUrl: string | null = null;
  try {
    const loaded = await loadImageElement(file);
    objectUrl = loaded.objectUrl;
    const { img } = loaded;

    let width = img.naturalWidth || img.width;
    let height = img.naturalHeight || img.height;

    if (width > maxWidth) {
      height = Math.round((height * maxWidth) / width);
      width = maxWidth;
    }

    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, width);
    canvas.height = Math.max(1, height);

    const ctx = canvas.getContext('2d');
    if (!ctx) {
      const base64 = await blobToBase64(file);
      return { base64, mimeType: file.type || 'image/jpeg', blob: file };
    }

    ctx.fillStyle = '#FFFFFF';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);

    const compressedBlob = await new Promise<Blob>((resolve, reject) => {
      canvas.toBlob(
        (b) => (b ? resolve(b) : reject(new Error('Canvas JPEG export failed'))),
        'image/jpeg',
        quality
      );
    });

    const base64 = await blobToBase64(compressedBlob);
    return { base64, mimeType: 'image/jpeg', blob: compressedBlob };
  } catch {
    const base64 = await blobToBase64(file);
    return { base64, mimeType: file.type || 'image/jpeg', blob: file };
  } finally {
    if (objectUrl) URL.revokeObjectURL(objectUrl);
  }
}

/**
 * Computes ratio of non-alphanumeric symbol characters (excluding whitespace) in a line.
 */
function nonAlphanumericRatio(line: string): number {
  const noSpaces = line.replace(/\s+/g, '');
  if (!noSpaces) return 1;
  const alnum = noSpaces.replace(/[^a-zA-Z0-9]/g, '').length;
  return 1 - alnum / noSpaces.length;
}

/**
 * Strips lines containing >40% non-alphanumeric garbage or almost no letters/digits.
 */
export function filterOcrGarbageLines(rawText: string): string[] {
  return rawText
    .replace(/\r\n/g, '\n')
    .split('\n')
    .map((line) => line.replace(/\s+/g, ' ').trim())
    .filter((line) => {
      if (line.length < 3) return false;
      const alnumCount = (line.match(/[a-zA-Z0-9]/g) || []).length;
      if (alnumCount < 3) return false;
      if (nonAlphanumericRatio(line) > 0.4) return false;
      return true;
    });
}

function inferCategoryFromText(text: string): ProductCategory {
  const lower = text.toLowerCase();
  const cosmeticHits = [
    'aqua',
    'sodium laureth',
    'sodium lauryl',
    'paraben',
    'cocamidopropyl',
    'shampoo',
    'conditioner',
    'face wash',
    'cleanser',
    'moisturizer',
    'lotion',
    'external use only',
    'parfum',
    'phenoxyethanol',
    'dimethicone',
    'cosmetic',
    'skin care',
  ].filter((kw) => lower.includes(kw)).length;

  const foodHits = [
    'fssai',
    'energy',
    'kcal',
    'carbohydrate',
    'protein',
    'sugar',
    'wheat flour',
    'maida',
    'milk solids',
    'spices',
    'edible vegetable oil',
    'nutrition facts',
    'nutritional information',
    'serving size',
    'trans fat',
  ].filter((kw) => lower.includes(kw)).length;

  return cosmeticHits > foodHits ? 'cosmetic' : 'food';
}

/**
 * Only returns a line as productName if it looks like a real readable title line;
 * never guesses random OCR garbage, returning 'Scanned Label' instead.
 */
function extractProductName(lines: string[], overallConfidence?: number): string {
  if (typeof overallConfidence === 'number' && overallConfidence < 45) {
    return 'Scanned Label';
  }

  for (const line of lines.slice(0, 8)) {
    const clean = line.replace(/\s+/g, ' ').trim();
    if (clean.length < 4 || clean.length > 58) continue;
    if (HEADER_SKIP_REGEX.test(clean)) continue;
    if (/^\d[\d\s./-]*$/.test(clean)) continue;
    if (nonAlphanumericRatio(clean) > 0.18) continue;

    // Require clear alphabetic words (at least one 3+ letter word and >= 60% letters/spaces)
    const words = clean.split(' ').filter(Boolean);
    const hasClearWord = words.some((w) => /^[a-zA-Z]{3,}$/.test(w.replace(/[^a-zA-Z]/g, '')));
    const avgWordLen = words.reduce((acc, w) => acc + w.length, 0) / Math.max(1, words.length);

    if (!hasClearWord || avgWordLen < 2.8) continue;
    return clean;
  }

  return 'Scanned Label';
}

function extractIngredientsBlock(cleanedText: string): string {
  const blockMatch = cleanedText.match(
    /(?:ingredients?|composition)\s*[:-]?\s*([\s\S]+?)(?=\n\s*(?:nutrition(?:al)?|allergen|contains\s+added|mrp\b|net\s*(?:wt|qty|quantity|weight)|mfd\.?\s*by|manufactured\s*by|marketed\s*by|packed\s*by|fssai|best\s*before|use\s*by|exp(?:iry)?\b|batch\b|storage|directions|how\s+to\s+use)|$)/i
  );

  if (blockMatch && blockMatch[1]) {
    const cleaned = blockMatch[1]
      .replace(/\r?\n+/g, ' ')
      .replace(/\s+/g, ' ')
      .replace(/^[:.\-\s]+/, '')
      .trim();
    // Require meaningful alphabetic ingredient tokens rather than noise/digits
    if (cleaned.length >= 6 && /[a-zA-Z]{3,}/.test(cleaned)) {
      return cleaned;
    }
  }

  return '';
}

/**
 * Parses cleaned OCR label text with dedicated Indian & global packaging regex extractors.
 */
export function parseLabelOcrText(
  rawText: string,
  options: { confidence?: number; preferredName?: string } = {}
): ParsedOcrLabel {
  const cleanedLines = filterOcrGarbageLines(rawText);
  const cleanedText = cleanedLines.join('\n').trim();

  // 1. MRP Extraction
  const mrpExplicitMatch = cleanedText.match(
    /M\.?R\.?P\.?\s*(?:\([^)]*\))?\s*[:-]?\s*(?:₹|Rs\.?|INR|Re\.?)?\s*(\d+(?:\.\d{1,2})?)/i
  );
  const mrpCurrencyMatch = cleanedText.match(/(?:₹|Rs\.?|INR)\s*(\d+(?:\.\d{1,2})?)/i);
  const mrpValue = mrpExplicitMatch?.[1] || mrpCurrencyMatch?.[1];
  const mrp = mrpValue ? `₹${mrpValue}` : undefined;

  // 2. Net Quantity / Weight Extraction
  const netQtyExplicitMatch = cleanedText.match(
    /Net\s*(?:Wt|Weight|Qty|Quantity|Vol|Volume|Contents?)?\.?\s*[:-]?\s*(\d+(?:\.\d+)?\s*(?:g|gm|gms|kg|ml|l|ltr))\b/i
  );
  const netQtyFallbackMatch = cleanedText.match(
    /\b(\d+(?:\.\d+)?\s*(?:gm|gms|kg|ml|ltr))\b/i
  );
  const netQuantity = (netQtyExplicitMatch?.[1] || netQtyFallbackMatch?.[1])
    ?.replace(/\s+/g, ' ')
    .trim();

  // 3. Expiry / Best Before Date Extraction
  const expiryMatch = cleanedText.match(
    /(?:EXP(?:IRY)?|USE\s*BY|BEST\s*BEFORE|B\.?B\.?)\s*(?:DATE)?\s*[:-]?\s*([A-Za-z0-9/\s-]{4,24}?)(?=\s*(?:\n|MRP|MFG|MFD|BATCH|LOT|₹|Rs\.|$))/i
  );
  const expiryDate = expiryMatch?.[1]?.replace(/\s+/g, ' ').trim();

  // 4. Manufacture Date & Batch Extraction
  const mfgMatch = cleanedText.match(
    /(?:MFD|MFG|PKD|PACKED)\s*(?:ON|DATE)?\s*[:-]?\s*([A-Za-z0-9/\s-]{4,20}?)(?=\s*(?:\n|EXP|USE|BEST|BATCH|LOT|$))/i
  );
  const manufactureDate = mfgMatch?.[1]?.replace(/\s+/g, ' ').trim();

  const batchMatch = cleanedText.match(
    /(?:BATCH\s*(?:NO\.?)?|LOT\s*(?:NO\.?)?)\s*[:-]?\s*([A-Z0-9/-]{3,20})/i
  );
  const batchNumber = batchMatch?.[1]?.trim();

  // 5. Manufacturer / Marketed By & FSSAI Lic. No. Extraction
  const mfrMatch = cleanedText.match(
    /(?:Mfd\.?\s*by|Manufactured\s*by|Marketed\s*by|Packed\s*by)\s*[:-]?\s*([^\n]{4,90})/i
  );
  const manufacturer = mfrMatch?.[1]?.replace(/\s+/g, ' ').trim();

  const fssaiMatch = cleanedText.match(
    /(?:FSSAI(?:\s*Lic\.?\s*(?:No\.?)?)?\s*[:-]?\s*)(\d{14})/i
  );
  const fssaiStandalone = cleanedText.match(/\b(1\d{13}|2\d{13})\b/);
  const fssaiLicense = fssaiMatch?.[1] || fssaiStandalone?.[1];

  // 6. Product Name & Ingredients
  const inferredName = extractProductName(cleanedLines, options.confidence);
  const productName =
    options.preferredName && options.preferredName.trim()
      ? options.preferredName.trim()
      : inferredName;

  const ingredientsText = extractIngredientsBlock(cleanedText);
  const category = inferCategoryFromText(cleanedText);

  const brand = manufacturer
    ? manufacturer.split(/,|\.|Pvt|Ltd|Limited/i)[0].trim() || 'Label OCR Scan'
    : 'Label OCR Scan';

  const lowConfidence =
    (typeof options.confidence === 'number' && options.confidence < 55) ||
    !ingredientsText;

  return {
    rawText: rawText.trim(),
    cleanedText,
    confidence: options.confidence,
    lowConfidence,
    productName,
    brand,
    category,
    ingredientsText,
    mrp,
    netQuantity,
    expiryDate,
    manufactureDate,
    batchNumber,
    manufacturer,
    fssaiLicense,
  };
}

/**
 * Runs client-side Tesseract OCR on a clean 1400px JPEG (0.85) without thresholding,
 * strictly extracting "Ingredients"/"Composition" and structured pack regex fields.
 */
export async function extractLabelWithOcr(
  imageFile: File | Blob,
  onProgress?: (progressPct: number, statusMessage: string) => void
): Promise<ParsedOcrLabel> {
  onProgress?.(10, 'Preparing label photo for local OCR...');
  const resized = await compressLabelImage(imageFile, 1400, 0.85);

  onProgress?.(20, 'Initializing local Tesseract OCR...');
  const result = await Tesseract.recognize(resized.blob, 'eng', {
    logger: (m) => {
      if (typeof m.progress === 'number') {
        const pct = Math.max(20, Math.min(98, Math.round(20 + m.progress * 78)));
        const stage =
          m.status === 'recognizing text'
            ? `Reading label... ${pct}%`
            : `Preparing OCR (${m.status})... ${pct}%`;
        onProgress?.(pct, stage);
      }
    },
  });

  onProgress?.(100, 'Local OCR complete! Filtering & parsing metadata...');

  const dataAny = result.data as unknown as {
    text?: string;
    confidence?: number;
    lines?: Array<{ text?: string; confidence?: number }>;
  };

  // Filter out low-confidence (< 55) OCR lines when line confidence metrics are returned
  let textToParse = dataAny?.text || '';
  if (Array.isArray(dataAny?.lines) && dataAny.lines.length > 0) {
    const confidentLines = dataAny.lines
      .filter((l) => (typeof l.confidence === 'number' ? l.confidence >= 55 : true))
      .map((l) => l.text || '')
      .filter(Boolean);
    if (confidentLines.length > 0) {
      textToParse = confidentLines.join('\n');
    }
  }

  const confidence =
    typeof dataAny?.confidence === 'number'
      ? Math.round(dataAny.confidence)
      : undefined;

  return parseLabelOcrText(textToParse, { confidence });
}

/**
 * Converts parsed OCR label data into a full ProductAnalysis object scored by analyzeIngredients.
 */
export function buildProductAnalysisFromOcr(
  parsed: ParsedOcrLabel,
  imagePreviewUrl?: string,
  options?: { geminiError?: string }
): ProductAnalysis {
  const hasValidIngredients = Boolean(
    parsed.ingredientsText && parsed.ingredientsText.trim().length > 0
  );
  const analysisText = hasValidIngredients ? parsed.ingredientsText : 'Not listed';
  const safety = analyzeIngredients(analysisText, {
    name: parsed.productName,
    brand: parsed.brand,
    category: parsed.category,
  });

  const missingFields: string[] = [];
  if (!parsed.mrp) missingFields.push('Maximum Retail Price (MRP)');
  if (!parsed.netQuantity) missingFields.push('Net Quantity / Weight');
  if (!parsed.expiryDate) missingFields.push('Expiry / Best Before Date');
  if (!parsed.manufacturer) missingFields.push('Manufacturer / Packer Details');

  const compliant = missingFields.length === 0;
  const complianceScore = Math.max(20, Math.round(((4 - missingFields.length) / 4) * 100));

  const ocrMetadata: OcrExtractedMetadata = {
    rawText: hasValidIngredients ? parsed.rawText : '',
    cleanedText: hasValidIngredients ? parsed.ingredientsText : '',
    confidence: parsed.confidence,
    productName: parsed.productName,
    mrp: parsed.mrp,
    netQuantity: parsed.netQuantity,
    expiryDate: parsed.expiryDate,
    manufacturer: parsed.manufacturer,
    fssaiLicense: parsed.fssaiLicense,
    ingredientsText: parsed.ingredientsText || undefined,
    engine: 'local_ocr',
    lowConfidence: parsed.lowConfidence || !hasValidIngredients,
    geminiError: options?.geminiError,
  };

  const { subCategory, alternatives } = getStrictCategoryAlternatives({
    productName: parsed.productName,
    brand: parsed.brand,
    category: parsed.category,
    ingredientsText: analysisText,
    currentScore: safety.score,
  });

  const resolvedSummary = hasValidIngredients
    ? safety.summary
    : 'Could not read ingredients clearly from photo. Please paste or enter the ingredients below to compute a safety score.';

  return {
    id: `ocr-scan-${Date.now()}`,
    source: 'Label OCR',
    sourceType: 'ocr_label',
    ocrEngine: 'local_ocr',
    name: parsed.productName || 'Scanned Label',
    brand: parsed.brand || 'Label OCR Scan',
    quantity: parsed.netQuantity,
    category: parsed.category,
    subCategory,
    canonicalCategory: subCategory,
    score: safety.score,
    safetyScore: safety.safetyScore,
    ratingTier: safety.ratingTier,
    ratingLabel: safety.ratingLabel,
    summary: resolvedSummary,
    image: imagePreviewUrl,
    imageUrl:
      imagePreviewUrl ||
      (parsed.category === 'cosmetic'
        ? 'https://images.unsplash.com/photo-1535585209827-a15fcdbc4c2d?auto=format&fit=crop&w=800&q=80'
        : 'https://images.unsplash.com/photo-1546069901-ba9599a7e63c?auto=format&fit=crop&w=800&q=80'),
    ingredientsText: hasValidIngredients ? parsed.ingredientsText : 'Not listed',
    ingredientsList: hasValidIngredients
      ? parsed.ingredientsText
          .split(/,|;|\n/)
          .map((s) => s.trim())
          .filter(Boolean)
      : [],
    flaggedIngredients: safety.flaggedIngredients,
    positivePoints: safety.positivePoints,
    negativePoints: safety.negativePoints,
    legalMetrology: {
      compliant,
      mrp: parsed.mrp || 'Not detected on crop',
      netQuantity: parsed.netQuantity || 'Not detected on crop',
      expiryDate: parsed.expiryDate,
      manufactureDate: parsed.manufactureDate,
      batchNumber: parsed.batchNumber,
      manufacturerName: parsed.manufacturer,
      fssaiLicenseNumber: parsed.fssaiLicense,
      missingFields,
      complianceScore,
      notes: compliant
        ? 'All key Legal Metrology (Packaged Commodities) Rules, 2011 fields extracted via local OCR.'
        : `Extracted ${4 - missingFields.length} of 4 key PCR 2011 fields via local OCR. Verify unclear text below if cropped.`,
    },
    alternatives,
    scannedAt: new Date().toISOString(),
    packVerified: compliant,
    ocrMetadata,
    needsInfo: safety.needsInfo || parsed.lowConfidence,
    scoreBreakdown: safety.scoreBreakdown,
  };
}
