interface ServerlessReq {
  method?: string;
  query?: Record<string, string | string[] | undefined>;
}

interface ServerlessRes {
  status: (code: number) => ServerlessRes;
  json: (body: unknown) => void;
  setHeader: (name: string, value: string) => void;
  end: (body?: string) => void;
}

interface OffProductPayload {
  code?: string;
  product_name?: string;
  product_name_en?: string;
  brands?: string;
  quantity?: string;
  image_front_url?: string;
  image_url?: string;
  categories?: string;
  categories_tags?: string[];
  ingredients_text?: string;
  ingredients_text_en?: string;
  allergens?: string;
  allergens_tags?: string[];
  additives_tags?: string[];
  nutriscore_grade?: string;
  nova_group?: number;
  ecoscore_grade?: string;
  nutriments?: Record<string, number | string>;
}

const SAFE_HEADERS = {
  'User-Agent': 'SafeScan/1.0 (https://safescan.ai; contact@safescan.ai)',
  Accept: 'application/json',
};

function decodeHtmlEntities(input: string): string {
  return input
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&nbsp;/g, ' ')
    .replace(/<[^>]+>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function extractIngredientsFromSnippets(snippets: string[]): string {
  for (const snippet of snippets) {
    const match = snippet.match(
      /(?:ingredients?|contains|composition)\s*[:-]\s*([^.|]{12,350})/i
    );
    if (match && match[1]) {
      return match[1].trim();
    }
  }
  return '';
}

async function fetchOpenFactsByBarcode(
  barcode: string
): Promise<{ source: string; product: OffProductPayload } | null> {
  const endpoints = [
    {
      source: 'Open Food Facts',
      url: `https://world.openfoodfacts.org/api/v2/product/${encodeURIComponent(barcode)}.json`,
    },
    {
      source: 'Open Food Facts',
      url: `https://in.openfoodfacts.org/api/v2/product/${encodeURIComponent(barcode)}.json`,
    },
    {
      source: 'Open Beauty Facts',
      url: `https://world.openbeautyfacts.org/api/v2/product/${encodeURIComponent(barcode)}.json`,
    },
    {
      source: 'Open Products Facts',
      url: `https://world.openproductsfacts.org/api/v2/product/${encodeURIComponent(barcode)}.json`,
    },
  ];

  const settled = await Promise.allSettled(
    endpoints.map(async (ep) => {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 5000);
      try {
        const res = await fetch(ep.url, {
          headers: SAFE_HEADERS,
          signal: controller.signal,
        });
        if (!res.ok) return null;
        const data = (await res.json()) as {
          status?: number;
          product?: OffProductPayload;
        };
        if (data && data.status === 1 && data.product) {
          return { source: ep.source, product: data.product };
        }
        return null;
      } finally {
        clearTimeout(timeout);
      }
    })
  );

  let bestPartial: { source: string; product: OffProductPayload } | null = null;
  for (const r of settled) {
    if (r.status === 'fulfilled' && r.value) {
      const hasIngredients = Boolean(
        r.value.product.ingredients_text_en || r.value.product.ingredients_text
      );
      if (hasIngredients) {
        return r.value;
      }
      if (!bestPartial) {
        bestPartial = r.value;
      }
    }
  }

  return bestPartial;
}

async function scrapeDuckDuckGoSnippets(query: string): Promise<{
  title?: string;
  brand?: string;
  ingredientsText?: string;
  snippets: string[];
} | null> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 5500);
  try {
    const searchUrl = `https://html.duckduckgo.com/html/?q=${encodeURIComponent(
      `${query} ingredients`
    )}`;
    const res = await fetch(searchUrl, {
      headers: {
        'User-Agent': 'SafeScan/1.0 (https://safescan.ai; consumer-safety-bot)',
        Accept: 'text/html',
      },
      signal: controller.signal,
    });
    if (!res.ok) return null;

    const html = await res.text();
    const titleMatches = Array.from(
      html.matchAll(/class="result__a"[^>]*>([\s\S]*?)<\/a>/gi)
    ).map((m) => decodeHtmlEntities(m[1]));

    const snippetMatches = Array.from(
      html.matchAll(/class="result__snippet"[^>]*>([\s\S]*?)<\/a>/gi)
    ).map((m) => decodeHtmlEntities(m[1]));

    const ingredientsText = extractIngredientsFromSnippets(snippetMatches);
    const rawTitle = titleMatches[0] || '';
    const cleanedTitle = rawTitle
      .replace(/\s*[-|:]\s*(Ingredients|Amazon|Flipkart|BigBasket|Nykaa|Open Food Facts|Wikipedia).*$/i, '')
      .trim();

    if (!cleanedTitle && !ingredientsText && snippetMatches.length === 0) {
      return null;
    }

    return {
      title: cleanedTitle || undefined,
      ingredientsText: ingredientsText || undefined,
      snippets: snippetMatches.slice(0, 3),
    };
  } catch {
    return null;
  } finally {
    clearTimeout(timeout);
  }
}

export default async function handler(req: ServerlessReq, res: ServerlessRes) {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET,OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type');

  if (req.method === 'OPTIONS') {
    res.status(204).end();
    return;
  }

  const rawBarcode = Array.isArray(req.query?.barcode)
    ? req.query?.barcode[0]
    : req.query?.barcode;
  const rawName = Array.isArray(req.query?.name)
    ? req.query?.name[0]
    : req.query?.name;

  const barcode = (rawBarcode || '').trim();
  const name = (rawName || '').trim();

  if (!barcode && !name) {
    res.status(400).json({ found: false, error: 'Missing barcode or name query parameter.' });
    return;
  }

  try {
    // Step 1: Check Open Facts v2 APIs (including India regional endpoint)
    const offMatch = barcode ? await fetchOpenFactsByBarcode(barcode) : null;
    const p = offMatch?.product;
    const offIngredients = (p?.ingredients_text_en || p?.ingredients_text || '').trim();
    const offName = (p?.product_name || p?.product_name_en || '').trim();

    // If OFF has full name + ingredients, return directly
    if (p && offIngredients) {
      res.status(200).json({
        found: true,
        source: offMatch.source,
        product: {
          code: p.code || barcode,
          product_name: offName || name || `Product ${barcode}`,
          brands: p.brands || 'Brand Unspecified',
          quantity: p.quantity || '',
          image_front_url: p.image_front_url || p.image_url,
          categories: p.categories || '',
          categories_tags: p.categories_tags || [],
          ingredients_text: offIngredients,
          allergens: p.allergens || '',
          allergens_tags: p.allergens_tags || [],
          additives_tags: p.additives_tags || [],
          nutriscore_grade: p.nutriscore_grade,
          nova_group: p.nova_group,
          ecoscore_grade: p.ecoscore_grade,
          nutriments: p.nutriments || {},
        },
      });
      return;
    }

    // Step 2: Lightweight HTML scrape of DuckDuckGo search snippets when ingredients or product info missing
    const searchQuery = [offName || name, barcode].filter(Boolean).join(' ').trim();
    const scraped = searchQuery ? await scrapeDuckDuckGoSnippets(searchQuery) : null;

    if (p || scraped) {
      const resolvedName = offName || name || scraped?.title || (barcode ? `Product ${barcode}` : 'Scraped Product');
      const resolvedIngredients = offIngredients || scraped?.ingredientsText || '';

      res.status(200).json({
        found: true,
        source: offMatch?.source || 'Web Search Fallback',
        product: {
          code: p?.code || barcode || `web-${Date.now()}`,
          product_name: resolvedName,
          brands: p?.brands || scraped?.brand || 'Web Verified Entry',
          quantity: p?.quantity || '',
          image_front_url: p?.image_front_url || p?.image_url,
          categories: p?.categories || '',
          categories_tags: p?.categories_tags || [],
          ingredients_text: resolvedIngredients,
          allergens: p?.allergens || '',
          allergens_tags: p?.allergens_tags || [],
          additives_tags: p?.additives_tags || [],
          nutriscore_grade: p?.nutriscore_grade,
          nova_group: p?.nova_group,
          ecoscore_grade: p?.ecoscore_grade,
          nutriments: p?.nutriments || {},
        },
      });
      return;
    }

    res.status(200).json({ found: false });
  } catch (err) {
    res.status(200).json({
      found: false,
      error: err instanceof Error ? err.message : 'Lookup failed',
    });
  }
}
