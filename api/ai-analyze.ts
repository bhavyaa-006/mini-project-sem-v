interface AiServerlessReq {
  method?: string;
  body?: unknown;
}

interface AiServerlessRes {
  status: (code: number) => AiServerlessRes;
  json: (body: unknown) => void;
  setHeader: (name: string, value: string) => void;
  end: (body?: string) => void;
}

interface AiAnalyzeRequestBody {
  mode?: 'label_image' | 'ingredients_or_product';
  imageBase64?: string;
  mimeType?: string;
  productName?: string;
  rawText?: string;
}

export interface GeminiFlaggedIngredient {
  name: string;
  reason: string;
  severity: 'low' | 'moderate' | 'high' | 'info';
}

export interface GeminiAlternative {
  name: string;
  brand: string;
  whySafer: string;
}

export interface GeminiAnalysisPayload {
  productName: string;
  brand: string;
  category: 'food' | 'cosmetic';
  ingredients: string[];
  mrp: string | null;
  netQuantity: string | null;
  expiryDate: string | null;
  manufacturer: string | null;
  safetyScore: number;
  verdict: 'Safe' | 'Attention' | 'Flagged';
  summary: string;
  aiSummary: string;
  flaggedIngredients: GeminiFlaggedIngredient[];
  alternatives: GeminiAlternative[];
}

const SYSTEM_INSTRUCTIONS = `You are SafeScan & PackCheck AI, an expert food toxicology, cosmetic INCI safety, and Indian Legal Metrology (Packaged Commodities Rules 2011 & FSSAI) analyst.

Analyze the provided label image or ingredient/product text and return ONLY valid JSON matching this exact schema:
{
  "productName": "string (infer clearly; use 'Scanned Label' if unclear, never empty)",
  "brand": "string (infer brand or 'Unspecified Brand')",
  "category": "food" | "cosmetic",
  "ingredients": ["string"],
  "mrp": "string | null (e.g., '₹40.00' if visible)",
  "netQuantity": "string | null (e.g., '100 g' or '250 ml' if visible)",
  "expiryDate": "string | null",
  "manufacturer": "string | null (include FSSAI Lic No if visible)",
  "safetyScore": number (integer 0-100; 75-100 Safe, 50-74 Attention, 0-49 Flagged),
  "verdict": "Safe" | "Attention" | "Flagged",
  "aiSummary": "string (2-3 concise plain-English consumer safety sentences covering key positives, risks, and packaging transparency)",
  "flaggedIngredients": [
    {
      "name": "string",
      "reason": "string",
      "severity": "low" | "moderate" | "high" | "info"
    }
  ],
  "alternatives": [
    {
      "name": "string",
      "brand": "string",
      "whySafer": "string"
    }
  ]
}

STRICT RULES:
1. Flag parabens, SLS/SLES, phthalates, triclosan, BHA/BHT, titanium dioxide, palm oil, high-fructose corn syrup, hydrogenated oils, artificial azo dyes, sodium benzoate, and excessive sugar/salt/saturated fat.
2. STRICT CATEGORY MATCHING ON ALTERNATIVES: Only return alternatives from the EXACT same product sub-category (e.g., if the product is instant noodles, only suggest healthier instant/millet noodles; if none exist, return an empty array []). NEVER suggest an unrelated category.`;

function normalizeSeverity(val: unknown): 'low' | 'moderate' | 'high' | 'info' {
  const s = String(val || '').toLowerCase();
  if (s === 'high' || s === 'critical') return 'high';
  if (s === 'moderate' || s === 'medium') return 'moderate';
  if (s === 'info') return 'info';
  return 'low';
}

function normalizeVerdict(val: unknown, score: number): 'Safe' | 'Attention' | 'Flagged' {
  const s = String(val || '').toLowerCase();
  if (s === 'safe') return 'Safe';
  if (s === 'attention') return 'Attention';
  if (s === 'flagged') return 'Flagged';
  if (score >= 75) return 'Safe';
  if (score >= 50) return 'Attention';
  return 'Flagged';
}

function sanitizePayload(raw: Record<string, unknown>): GeminiAnalysisPayload {
  const rawScore = Number(raw.safetyScore);
  const safetyScore = Number.isFinite(rawScore)
    ? Math.max(5, Math.min(98, Math.round(rawScore)))
    : 70;

  const category = String(raw.category || '').toLowerCase() === 'cosmetic' ? 'cosmetic' : 'food';

  const ingredients = Array.isArray(raw.ingredients)
    ? raw.ingredients.map((i) => String(i || '').trim()).filter(Boolean)
    : [];

  const flaggedIngredients: GeminiFlaggedIngredient[] = Array.isArray(raw.flaggedIngredients)
    ? raw.flaggedIngredients
        .filter((f): f is Record<string, unknown> => Boolean(f && typeof f === 'object'))
        .map((f) => ({
          name: String(f.name || 'Flagged Substance').trim(),
          reason: String(f.reason || 'Potential health or nutritional concern.').trim(),
          severity: normalizeSeverity(f.severity),
        }))
    : [];

  const alternatives: GeminiAlternative[] = Array.isArray(raw.alternatives)
    ? raw.alternatives
        .filter((a): a is Record<string, unknown> => Boolean(a && typeof a === 'object' && a.name))
        .slice(0, 3)
        .map((a) => ({
          name: String(a.name || '').trim(),
          brand: String(a.brand || 'Clean Alternative').trim(),
          whySafer: String(a.whySafer || 'Cleaner formulation without high-risk additives.').trim(),
        }))
    : [];

  const toOptionalString = (val: unknown): string | null => {
    if (val === undefined || val === null) return null;
    const s = String(val).trim();
    if (!s || s.toLowerCase() === 'null' || s.toLowerCase() === 'n/a') return null;
    return s;
  };

  const resolvedSummary =
    toOptionalString(raw.aiSummary) ||
    toOptionalString(raw.summary) ||
    'Evaluated using AI label & toxicological inspection.';

  return {
    productName: toOptionalString(raw.productName) || 'Scanned Label',
    brand: toOptionalString(raw.brand) || 'Brand Unspecified',
    category,
    ingredients,
    mrp: toOptionalString(raw.mrp),
    netQuantity: toOptionalString(raw.netQuantity),
    expiryDate: toOptionalString(raw.expiryDate),
    manufacturer: toOptionalString(raw.manufacturer),
    safetyScore,
    verdict: normalizeVerdict(raw.verdict, safetyScore),
    summary: resolvedSummary,
    aiSummary: resolvedSummary,
    flaggedIngredients,
    alternatives,
  };
}

async function callGeminiWithModel(
  model: string,
  apiKey: string,
  parts: Array<Record<string, unknown>>
): Promise<{ ok: true; result: GeminiAnalysisPayload } | { ok: false; error: string }> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 14000);

  try {
    const endpoint = `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${encodeURIComponent(
      apiKey.trim()
    )}`;

    const geminiRes = await fetch(endpoint, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        contents: [{ role: 'user', parts }],
        generationConfig: {
          responseMimeType: 'application/json',
          temperature: 0.1,
        },
      }),
      signal: controller.signal,
    });

    if (!geminiRes.ok) {
      let apiErrDetail = '';
      try {
        const errJson = (await geminiRes.json()) as { error?: { message?: string } };
        apiErrDetail = errJson?.error?.message ? `: ${errJson.error.message}` : '';
      } catch {
        // ignore JSON parse failure on error body
      }
      return {
        ok: false,
        error: `${model} HTTP ${geminiRes.status}${apiErrDetail}`,
      };
    }

    const geminiData = (await geminiRes.json()) as {
      candidates?: Array<{
        content?: { parts?: Array<{ text?: string }> };
      }>;
    };

    const rawText = geminiData?.candidates?.[0]?.content?.parts?.[0]?.text;
    if (!rawText) {
      return {
        ok: false,
        error: `${model} returned an empty response`,
      };
    }

    const cleanJson = rawText
      .replace(/^```json\s*/i, '')
      .replace(/^```\s*/i, '')
      .replace(/```$/i, '')
      .trim();

    const parsed = JSON.parse(cleanJson) as Record<string, unknown>;
    return {
      ok: true,
      result: sanitizePayload(parsed),
    };
  } catch (err) {
    const message = err instanceof Error ? err.message : 'Request or JSON parse failed';
    return {
      ok: false,
      error: `${model}: ${message}`,
    };
  } finally {
    clearTimeout(timeout);
  }
}

export default async function handler(req: AiServerlessReq, res: AiServerlessRes) {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'POST,OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type');

  if (req.method === 'OPTIONS') {
    res.status(204).end();
    return;
  }

  if (req.method !== 'POST') {
    res.status(200).json({ fallback: true, reason: 'Method not allowed (expected POST)' });
    return;
  }

  const apiKey = process.env.GEMINI_API_KEY;
  if (!apiKey || !apiKey.trim()) {
    res.status(200).json({ fallback: true, reason: 'GEMINI_API_KEY is not configured on server' });
    return;
  }

  let body: AiAnalyzeRequestBody;
  try {
    body =
      typeof req.body === 'string'
        ? (JSON.parse(req.body) as AiAnalyzeRequestBody)
        : ((req.body || {}) as AiAnalyzeRequestBody);
  } catch {
    res.status(200).json({ fallback: true, reason: 'Invalid JSON request body' });
    return;
  }

  const mode = body.mode || 'ingredients_or_product';
  const parts: Array<Record<string, unknown>> = [];

  if (mode === 'label_image') {
    if (!body.imageBase64) {
      res.status(200).json({ fallback: true, reason: 'Missing imageBase64 in request payload' });
      return;
    }
    const cleanBase64 = body.imageBase64
      .replace(/^data:image\/\w+;base64,/, '')
      .replace(/^data:[^;]+;base64,/, '')
      .trim();

    parts.push({
      text: `${SYSTEM_INSTRUCTIONS}\n\nExtract all visible product metadata (name, brand, MRP, net quantity, expiry date, manufacturer, FSSAI license, and ingredients list) from this packaging label image and return the strict JSON safety audit.`,
    });
    parts.push({
      inlineData: {
        mimeType: body.mimeType || 'image/jpeg',
        data: cleanBase64,
      },
    });
  } else {
    const contextParts = [
      body.productName ? `Product Name: ${body.productName}` : '',
      body.rawText ? `Ingredients / Label / Scraped Context:\n${body.rawText}` : '',
    ]
      .filter(Boolean)
      .join('\n\n');

    if (!contextParts) {
      res.status(200).json({ fallback: true, reason: 'No text context supplied' });
      return;
    }

    parts.push({
      text: `${SYSTEM_INSTRUCTIONS}\n\nAnalyze the following product & ingredient text and return the strict JSON safety audit:\n\n${contextParts}`,
    });
  }

  const primary = await callGeminiWithModel('gemini-2.5-flash', apiKey, parts);
  if (primary.ok) {
    res.status(200).json({
      fallback: false,
      aiEnhanced: true,
      modelUsed: 'gemini-2.5-flash',
      result: primary.result,
    });
    return;
  }

  const retry = await callGeminiWithModel('gemini-2.0-flash', apiKey, parts);
  if (retry.ok) {
    res.status(200).json({
      fallback: false,
      aiEnhanced: true,
      modelUsed: 'gemini-2.0-flash',
      result: retry.result,
    });
    return;
  }

  res.status(200).json({
    fallback: true,
    reason: `${primary.error} | Retry failed: ${retry.error}`,
  });
}
