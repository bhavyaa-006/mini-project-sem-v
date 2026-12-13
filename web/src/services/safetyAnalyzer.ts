import type {
  FlaggedIngredient,
  HazardLevel,
  NutriScoreGrade,
  ProductCategory,
  ProductNutriments,
  RatingTier,
  ScoreBreakdownItem,
} from '../types/api';
import { getRatingLabel, getRatingTier } from '../types/api';
import { initialHazardIngredients } from '../mockData';

interface BuiltinConcernRule {
  id: string;
  name: string;
  patterns: string[];
  hazardLevel: HazardLevel;
  category: string;
  reason: string;
  scientificDetails: string;
  regulatoryStatus: string;
  dataSource: string;
  eNumber?: string;
}

/**
 * Built-in local toxicological & nutritional concern rules (food + cosmetic)
 */
const BUILTIN_CONCERN_RULES: BuiltinConcernRule[] = [
  {
    id: 'rule-parabens',
    name: 'Parabens (Alkyl p-hydroxybenzoates)',
    patterns: ['paraben', 'methylparaben', 'propylparaben', 'butylparaben', 'ethylparaben', 'isobutylparaben', 'e218', 'e216', 'ins 218'],
    hazardLevel: 'high',
    category: 'Synthetic Preservative',
    reason: 'Potential endocrine disruptor with weak estrogenic receptor binding affinity and contact dermatitis risk.',
    scientificDetails: 'Alkyl parabens can accumulate in dermal tissues and mimic endogenous estrogen signaling.',
    regulatoryStatus: 'Restricted by EU SCCS and monitored under CDSCO / BIS cosmetic guidelines.',
    dataSource: 'EWG / EU SCCS Verified',
  },
  {
    id: 'rule-sls-sles',
    name: 'Sodium Lauryl / Laureth Sulfate (SLS / SLES)',
    patterns: ['sodium lauryl sulfate', 'sodium laureth sulfate', 'sles', 'sodium lauryl ether sulfate', 'ammonium laureth sulfate'],
    hazardLevel: 'high',
    category: 'Surfactant / Foaming Agent',
    reason: 'Harsh anionic surfactant that strips natural lipid barriers, causing scalp/skin irritation and possible 1,4-dioxane trace risk.',
    scientificDetails: 'Denatures stratum corneum proteins and increases transepidermal water loss on sensitive skin.',
    regulatoryStatus: 'Advised concentration limits under CIR Expert Panel & BIS IS 7884.',
    dataSource: 'CIR Panel / BIS Standard',
  },
  {
    id: 'rule-phthalates',
    name: 'Phthalates (DBP / DEP / DEHP)',
    patterns: ['phthalate', 'dibutyl phthalate', 'diethyl phthalate', 'diethylhexyl phthalate', 'dehp', 'dbp'],
    hazardLevel: 'high',
    category: 'Plasticizer / Fragrance Fixative',
    reason: 'Endocrine-disrupting chemical linked to reproductive toxicity and developmental hormone interference.',
    scientificDetails: 'Interferes with androgen biosynthesis and metabolic signaling.',
    regulatoryStatus: 'Prohibited or strictly restricted in cosmetics and food contact plastics (EU / BIS).',
    dataSource: 'EWG / EU REACH',
  },
  {
    id: 'rule-triclosan',
    name: 'Triclosan / Triclocarban',
    patterns: ['triclosan', 'triclocarban'],
    hazardLevel: 'high',
    category: 'Antimicrobial Agent',
    reason: 'Disrupts thyroid hormone regulation and contributes to antimicrobial bacterial resistance.',
    scientificDetails: 'Halogenated phenolic biocide that bioaccumulates in adipose tissue and aquatic ecosystems.',
    regulatoryStatus: 'Restricted in consumer washes by FDA & EU SCCS (<0.3% in select rinse-off items).',
    dataSource: 'EU SCCS / FDA Monograph',
  },
  {
    id: 'rule-bha-bht',
    name: 'BHA / BHT (Butylated Antioxidants)',
    patterns: ['butylated hydroxyanisole', 'butylated hydroxytoluene', 'e320', 'e321', 'ins 320', 'ins 321', ' bha', ' bht'],
    hazardLevel: 'moderate',
    category: 'Synthetic Antioxidant',
    reason: 'Suspected endocrine disruptor and possible human carcinogen (IARC Group 2B for BHA) upon chronic dietary exposure.',
    scientificDetails: 'Synthetic phenolic antioxidants used to prevent lipid rancidity in snacks and cosmetics.',
    regulatoryStatus: 'Maximum residue limits under FSSAI Additives Regulations & EU SCCS review.',
    dataSource: 'IARC / FSSAI',
    eNumber: 'INS 320 / 321',
  },
  {
    id: 'rule-titanium-dioxide',
    name: 'Titanium Dioxide (E171 / CI 77891)',
    patterns: ['titanium dioxide', 'e171', 'ins 171', 'ci 77891'],
    hazardLevel: 'high',
    category: 'Mineral Pigment / Whitener',
    reason: 'Nanoparticle ingestion risk in intestinal mucosa; flagged by EFSA as no longer safe as a food additive (E171).',
    scientificDetails: 'Ultrafine TiO2 particles may induce oxidative stress and potential DNA strand breaks when ingested.',
    regulatoryStatus: 'Banned as food additive E171 in EU (EFSA); restricted in aerosolized cosmetics.',
    dataSource: 'EU EFSA / FSSAI Review',
    eNumber: 'INS 171',
  },
  {
    id: 'rule-palm-oil',
    name: 'Palm Oil / Palmolein',
    patterns: ['palm oil', 'palmolein', 'palm kernel oil', 'palmate', 'refined palmolein', 'huile de palme'],
    hazardLevel: 'moderate',
    category: 'Saturated Lipid / Edible Oil',
    reason: 'High saturated fatty acid content (~50% palmitic acid); industrial refining can generate glycidyl esters and 3-MCPD.',
    scientificDetails: 'Elevated saturated lipid load increases LDL cholesterol when consumed frequently.',
    regulatoryStatus: 'Permitted under FSSAI with mandatory edible oil source declaration.',
    dataSource: 'Codex Alimentarius / WHO',
  },
  {
    id: 'rule-hfcs',
    name: 'High-Fructose Corn Syrup (HFCS)',
    patterns: ['high-fructose corn syrup', 'high fructose corn syrup', 'glucose-fructose syrup', 'isoglucose', 'hfcs', 'corn syrup solids'],
    hazardLevel: 'high',
    category: 'Refined Sweetener',
    reason: 'Rapidly absorbed free fructose drives hepatic de novo lipogenesis, insulin resistance, and glycemic spikes.',
    scientificDetails: 'Bypassing phosphofructokinase rate-limiting steps elevates triglyceride synthesis in the liver.',
    regulatoryStatus: 'Subject to WHO free-sugar reduction guidelines and FSSAI front-of-pack warning proposals.',
    dataSource: 'WHO / Codex Nutrition',
  },
  {
    id: 'rule-hydrogenated-oils',
    name: 'Hydrogenated / Partially Hydrogenated Oils (Trans Fat)',
    patterns: ['partially hydrogenated', 'hydrogenated vegetable oil', 'hydrogenated palm', 'hydrogenated oil', 'vanaspati', 'shortening'],
    hazardLevel: 'high',
    category: 'Industrial Trans Fat',
    reason: 'Source of industrial trans fatty acids directly linked to coronary artery disease, vascular inflammation, and LDL elevation.',
    scientificDetails: 'Trans isomers impair cell membrane fluidity and significantly elevate cardiovascular event risk.',
    regulatoryStatus: 'Strictly capped (<2% total fats/oils) by FSSAI Trans-Fat Elimination Mandate.',
    dataSource: 'FSSAI Trans-Fat Mandate',
  },
  {
    id: 'rule-artificial-dyes',
    name: 'Artificial Synthetic Dyes (Azo / Coal-Tar Colorants)',
    patterns: [
      'tartrazine',
      'sunset yellow',
      'allura red',
      'brilliant blue',
      'ponceau 4r',
      'carmoisine',
      'erythrosine',
      'ci 19140',
      'ci 42090',
      'ci 16035',
      'e102',
      'e110',
      'e122',
      'e124',
      'e127',
      'e129',
      'e133',
      'red 40',
      'yellow 5',
      'yellow 6',
      'blue 1',
    ],
    hazardLevel: 'moderate',
    category: 'Synthetic Colorant',
    reason: 'Linked to hypersensitivity reactions, urticaria, and behavioral hyperactivity attention concerns in sensitive children.',
    scientificDetails: 'Azo colorants can trigger non-IgE histamine degranulation in sensitized consumers.',
    regulatoryStatus: 'Requires warning labels in EU and strict maximum ppm limits under FSSAI & BIS.',
    dataSource: 'EFSA / FSSAI Colorant Panel',
  },
  {
    id: 'rule-sodium-benzoate',
    name: 'Sodium Benzoate (E211)',
    patterns: ['sodium benzoate', 'potassium benzoate', 'e211', 'ins 211', 'e212'],
    hazardLevel: 'moderate',
    category: 'Chemical Preservative',
    reason: 'Can form trace benzene (carcinogen) in the presence of ascorbic acid (Vitamin C) under heat/UV light exposure.',
    scientificDetails: 'Decarboxylation of benzoic acid in acidic beverages co-formulated with ascorbate.',
    regulatoryStatus: 'Capped at statutory ppm thresholds under FSSAI & Codex.',
    dataSource: 'FSSAI / FDA Beverage Safety',
    eNumber: 'INS 211',
  },
];

export interface SafetyAnalysisInput {
  name: string;
  brand: string;
  category: ProductCategory;
  ingredientsText: string;
  ingredientsList: string[];
  allergens: string[];
  additives: string[];
  nutriscore?: string;
  novaGroup?: number | string;
  nutriments: ProductNutriments;
}

export interface SafetyAnalysisResult {
  score: number;
  safetyScore?: number;
  ratingTier: RatingTier;
  ratingLabel: string;
  flaggedIngredients: FlaggedIngredient[];
  positivePoints: string[];
  negativePoints: string[];
  summary: string;
  needsInfo?: boolean;
  scoreBreakdown: ScoreBreakdownItem[];
}

function normalizeToken(value: string): string {
  return value.toLowerCase().replace(/\s+/g, ' ').trim();
}

/**
 * Local Ingredient & Nutrition Safety Analyzer
 * Computes flagged chemical/nutritional risks, 0-100 score, rating tier, and summary offline.
 */
export function analyzeProductSafety(input: SafetyAnalysisInput): SafetyAnalysisResult {
  const {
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
  } = input;

  const isCosmetic = category === 'cosmetic';
  const combinedHaystack = normalizeToken(
    [
      ingredientsText,
      ...ingredientsList,
      ...additives.map((a) => `${a} ${a.replace(/-/g, ' ')}`),
    ].join(' , ')
  );

  const flaggedIngredients: FlaggedIngredient[] = [];
  const seenKeys = new Set<string>();

  // 1. Check built-in food/cosmetic concern rules
  for (const rule of BUILTIN_CONCERN_RULES) {
    const matched = rule.patterns.some((pattern) => {
      const cleanPattern = pattern.trim().toLowerCase();
      if (cleanPattern.length <= 2) return false;
      return combinedHaystack.includes(cleanPattern);
    });

    if (matched && !seenKeys.has(rule.id)) {
      seenKeys.add(rule.id);
      flaggedIngredients.push({
        name: rule.name,
        hazardLevel: rule.hazardLevel,
        reason: rule.reason,
        category: rule.category,
        scientificDetails: rule.scientificDetails,
        regulatoryStatus: rule.regulatoryStatus,
        dataSource: rule.dataSource,
        isVerified: true,
        eNumber: rule.eNumber,
      });
    }
  }

  // 2. Cross-reference remaining items from the 18+ Admin Hazard Catalog without duplicates
  for (const hazard of initialHazardIngredients) {
    const lowerName = hazard.name.toLowerCase();
    // Skip if covered closely by built-in rules
    const alreadyCovered = Array.from(seenKeys).some((k) => {
      if (k === 'rule-parabens' && lowerName.includes('paraben')) return true;
      if (k === 'rule-sls-sles' && (lowerName.includes('laureth') || lowerName.includes('lauryl'))) return true;
      if (k === 'rule-titanium-dioxide' && lowerName.includes('titanium')) return true;
      if (k === 'rule-hfcs' && lowerName.includes('fructose')) return true;
      if (k === 'rule-hydrogenated-oils' && lowerName.includes('hydrogenated')) return true;
      if (k === 'rule-artificial-dyes' && (lowerName.includes('tartrazine') || lowerName.includes('19140'))) return true;
      if (k === 'rule-sodium-benzoate' && lowerName.includes('benzoate')) return true;
      return false;
    });
    if (alreadyCovered) continue;

    const terms = [hazard.name, ...hazard.aliases];
    const matched = terms.some((term) => {
      const cleanTerm = term.toLowerCase().trim();
      if (cleanTerm.length <= 2) return false;
      return (
        combinedHaystack.includes(cleanTerm) ||
        (hazard.eNumber ? combinedHaystack.includes(hazard.eNumber.toLowerCase()) : false)
      );
    });

    if (matched) {
      seenKeys.add(hazard.id);
      flaggedIngredients.push({
        name: hazard.name,
        hazardLevel: hazard.hazardLevel,
        reason: hazard.reason,
        category: hazard.category === 'food' ? 'Food Additive' : 'Cosmetic Chemical',
        scientificDetails: hazard.scientificDetails,
        regulatoryStatus: `Flagged under ${hazard.regulatorySource}`,
        dataSource: 'Catalog & Local Analyzer',
        isVerified: true,
        eNumber: hazard.eNumber,
      });
    }
  }

  // 3. Nutrition Threshold Checks (Food Products)
  const sugars = nutriments.sugars;
  const satFat = nutriments.saturatedFat;
  const salt = nutriments.salt;
  const proteins = nutriments.proteins;
  const fiber = nutriments.fiber;

  if (!isCosmetic) {
    if (sugars !== null && sugars > 15) {
      flaggedIngredients.push({
        name: `High Sugar Content (${sugars.toFixed(1)}g per 100g)`,
        hazardLevel: sugars >= 25 ? 'high' : 'moderate',
        reason: 'Exceeds 15g/100g threshold; high free-sugar load contributes to glycemic spikes and metabolic strain.',
        category: 'Nutritional Threshold Alert',
        scientificDetails: 'WHO recommends keeping free sugars below 10% of daily energy intake.',
        regulatoryStatus: 'Subject to FSSAI high-sugar nutritional threshold criteria.',
        dataSource: 'Open Facts Nutriments',
        isVerified: true,
      });
    }

    if (satFat !== null && satFat > 5) {
      flaggedIngredients.push({
        name: `High Saturated Fat (${satFat.toFixed(1)}g per 100g)`,
        hazardLevel: satFat >= 10 ? 'high' : 'moderate',
        reason: 'Exceeds 5g/100g saturated lipid threshold; excessive intake elevates LDL cholesterol.',
        category: 'Nutritional Threshold Alert',
        scientificDetails: 'High saturated fatty acid density correlates with cardiovascular risk markers.',
        regulatoryStatus: 'WHO / FSSAI saturated fat intake threshold.',
        dataSource: 'Open Facts Nutriments',
        isVerified: true,
      });
    }

    if (salt !== null && salt > 1.5) {
      flaggedIngredients.push({
        name: `High Salt / Sodium (${salt.toFixed(1)}g per 100g)`,
        hazardLevel: salt >= 2.5 ? 'high' : 'moderate',
        reason: 'Exceeds 1.5g/100g salt threshold; increases hypertension and cardiovascular risk.',
        category: 'Nutritional Threshold Alert',
        scientificDetails: 'WHO adult daily salt intake limit is 5g/day total.',
        regulatoryStatus: 'FSSAI High-Salt Labelling Reference.',
        dataSource: 'Open Facts Nutriments',
        isVerified: true,
      });
    }
  }

  // 4. Compute 0–100 Score dynamically with exact line-item breakdown
  let score: number;
  const scoreBreakdown: ScoreBreakdownItem[] = [];
  const validGrade =
    nutriscore && ['A', 'B', 'C', 'D', 'E'].includes(nutriscore.toUpperCase())
      ? (nutriscore.toUpperCase() as NutriScoreGrade)
      : undefined;

  if (!isCosmetic) {
    if (validGrade === 'A') {
      score = 92;
      scoreBreakdown.push({ label: 'Nutri-Score Grade A Base', points: 92, type: 'base' });
    } else if (validGrade === 'B') {
      score = 80;
      scoreBreakdown.push({ label: 'Nutri-Score Grade B Base', points: 80, type: 'base' });
    } else if (validGrade === 'C') {
      score = 62;
      scoreBreakdown.push({ label: 'Nutri-Score Grade C Base', points: 62, type: 'base' });
    } else if (validGrade === 'D') {
      score = 42;
      scoreBreakdown.push({ label: 'Nutri-Score Grade D Base', points: 42, type: 'base' });
    } else if (validGrade === 'E') {
      score = 24;
      scoreBreakdown.push({ label: 'Nutri-Score Grade E Base', points: 24, type: 'base' });
    } else {
      score = 78;
      scoreBreakdown.push({ label: 'Food Nutrition Baseline', points: 78, type: 'base' });

      const sugarPenalty = sugars !== null ? Math.round(Math.min(28, sugars * 0.8)) : 0;
      const saltPenalty = salt !== null ? Math.round(Math.min(20, salt * 6)) : 0;
      const satFatPenalty = satFat !== null ? Math.round(Math.min(20, satFat * 1.3)) : 0;
      const proteinBonus = proteins !== null ? Math.round(Math.min(10, proteins * 0.9)) : 0;
      const fiberBonus = fiber !== null ? Math.round(Math.min(8, fiber * 1.2)) : 0;

      if (sugarPenalty > 0) {
        score -= sugarPenalty;
        scoreBreakdown.push({
          label: `Sugar Load (${sugars?.toFixed(1)}g/100g)`,
          points: -sugarPenalty,
          type: 'deduction',
        });
      }
      if (saltPenalty > 0) {
        score -= saltPenalty;
        scoreBreakdown.push({
          label: `Salt / Sodium (${salt?.toFixed(1)}g/100g)`,
          points: -saltPenalty,
          type: 'deduction',
        });
      }
      if (satFatPenalty > 0) {
        score -= satFatPenalty;
        scoreBreakdown.push({
          label: `Saturated Fat (${satFat?.toFixed(1)}g/100g)`,
          points: -satFatPenalty,
          type: 'deduction',
        });
      }
      if (proteinBonus > 0) {
        score += proteinBonus;
        scoreBreakdown.push({
          label: `Protein Density (${proteins?.toFixed(1)}g/100g)`,
          points: proteinBonus,
          type: 'bonus',
        });
      }
      if (fiberBonus > 0) {
        score += fiberBonus;
        scoreBreakdown.push({
          label: `Dietary Fiber (${fiber?.toFixed(1)}g/100g)`,
          points: fiberBonus,
          type: 'bonus',
        });
      }
    }

    // Apply hazard penalties (avoid double counting nutrition threshold flags if Nutri-Score already reflects them)
    for (const fi of flaggedIngredients) {
      if (fi.category === 'Nutritional Threshold Alert') continue;
      if (fi.hazardLevel === 'high') {
        score -= 16;
        scoreBreakdown.push({ label: fi.name, points: -16, type: 'deduction' });
      } else if (fi.hazardLevel === 'moderate') {
        score -= 7;
        scoreBreakdown.push({ label: fi.name, points: -7, type: 'deduction' });
      }
    }

    if (novaGroup === 4 && !validGrade) {
      score -= 8;
      scoreBreakdown.push({ label: 'Ultra-Processed Formulation (NOVA 4)', points: -8, type: 'deduction' });
    }
  } else {
    score = 92;
    scoreBreakdown.push({ label: 'Cosmetic Safety Baseline', points: 92, type: 'base' });
    for (const fi of flaggedIngredients) {
      if (fi.hazardLevel === 'high') {
        score -= 26;
        scoreBreakdown.push({ label: fi.name, points: -26, type: 'deduction' });
      } else if (fi.hazardLevel === 'moderate') {
        score -= 12;
        scoreBreakdown.push({ label: fi.name, points: -12, type: 'deduction' });
      } else if (fi.hazardLevel === 'low') {
        score -= 4;
        scoreBreakdown.push({ label: fi.name, points: -4, type: 'deduction' });
      }
    }
  }

  score = Math.max(8, Math.min(98, Math.round(score)));
  const ratingTier = getRatingTier(score);
  const ratingLabel = getRatingLabel(ratingTier);

  // 5. Positive & Negative Points
  const positivePoints: string[] = [];
  const negativePoints: string[] = [];

  if (!isCosmetic) {
    if (validGrade === 'A' || validGrade === 'B') {
      positivePoints.push(`Favorable Nutri-Score grade (${validGrade})`);
    }
    if (proteins !== null && proteins >= 5) {
      positivePoints.push(`Good protein content (${proteins.toFixed(1)}g per 100g)`);
    }
    if (fiber !== null && fiber >= 3) {
      positivePoints.push(`Rich in dietary fiber (${fiber.toFixed(1)}g per 100g)`);
    }
    if (sugars !== null && sugars <= 5) {
      positivePoints.push('Low sugar formulation (<= 5g per 100g)');
    }
    if (satFat !== null && satFat <= 1.5) {
      positivePoints.push('Low saturated fat content (<= 1.5g per 100g)');
    }
    if (salt !== null && salt <= 0.3) {
      positivePoints.push('Low sodium / salt footprint');
    }
    if (novaGroup === 1) {
      positivePoints.push('Unprocessed or minimally processed food (NOVA Group 1)');
    }
  } else if (flaggedIngredients.length === 0) {
    positivePoints.push('Zero high-risk parabens, sulfates, phthalates, or triclosan detected');
  }

  if (allergens.length > 0) {
    negativePoints.push(`Declared allergens present: ${allergens.slice(0, 4).join(', ')}`);
  }

  for (const fi of flaggedIngredients) {
    negativePoints.push(`${fi.name}: ${fi.reason}`);
  }

  if (positivePoints.length === 0) {
    positivePoints.push('Product record retrieved with ingredient and packaging transparency data');
  }

  const summary = isCosmetic
    ? `${name} by ${brand}. ${
        flaggedIngredients.length > 0
          ? `Detected ${flaggedIngredients.length} flagged ingredient notice(s) requiring safety review.`
          : 'Clean cosmetic ingredient profile with zero high-concern chemicals detected.'
      }`
    : `${name} by ${brand}. ${
        validGrade
          ? `Nutri-Score ${validGrade} with a SafeScan score of ${score}/100.`
          : `Evaluated at ${score}/100 on ingredient & nutrient density.`
      } ${
        flaggedIngredients.length > 0
          ? `Flagged ${flaggedIngredients.length} additive or nutrition alert(s).`
          : 'No high-concern additives or excessive sugar/salt/fat thresholds triggered.'
      }`;

  const hasIngredients =
    Boolean(ingredientsText && ingredientsText !== 'Not listed' && ingredientsText.trim().length > 2) ||
    ingredientsList.length > 0;
  const hasNutritionData =
    Boolean(validGrade) ||
    sugars !== null ||
    satFat !== null ||
    salt !== null ||
    proteins !== null;
  const needsInfo = !hasIngredients && !hasNutritionData;

  return {
    score,
    safetyScore: isCosmetic ? score : undefined,
    ratingTier,
    ratingLabel,
    flaggedIngredients,
    positivePoints,
    negativePoints,
    summary,
    needsInfo,
    scoreBreakdown,
  };
}

export interface DietaryAllergenBadge {
  id: string;
  label: string;
  tone: 'warning' | 'danger' | 'veg' | 'nonveg' | 'info';
}

/**
 * Detects common allergens & dietary markers directly from ingredients and product metadata.
 */
export function detectAllergenAndDietaryBadges(params: {
  name?: string;
  category: ProductCategory;
  ingredientsText?: string;
  ingredientsList?: string[];
  allergens?: string[];
  nutriments?: ProductNutriments;
}): DietaryAllergenBadge[] {
  const { category, ingredientsText = '', ingredientsList = [], allergens = [], nutriments } = params;
  const haystack = `${ingredientsText} ${ingredientsList.join(' ')} ${allergens.join(' ')}`.toLowerCase();
  const badges: DietaryAllergenBadge[] = [];

  if (!haystack.trim() || haystack.trim() === 'not listed') {
    return badges;
  }

  if (/\b(wheat|maida|gluten|barley|rye|semolina|suji|durum)\b/i.test(haystack)) {
    badges.push({ id: 'gluten', label: 'Contains Gluten / Wheat', tone: 'warning' });
  }

  if (/\b(milk|dairy|lactose|whey|casein|butter|ghee|cream|milk solids|skimmed milk)\b/i.test(haystack)) {
    badges.push({ id: 'dairy', label: 'Contains Milk / Dairy', tone: 'info' });
  }

  if (/\b(soy|soya|soybean|soy lecithin|tofu)\b/i.test(haystack)) {
    badges.push({ id: 'soy', label: 'Contains Soy', tone: 'warning' });
  }

  if (/\b(peanut|groundnut|almond|hazelnut|cashew|walnut|pistachio|tree nut|nuts)\b/i.test(haystack)) {
    badges.push({ id: 'nuts', label: 'Contains Nuts / Peanuts', tone: 'danger' });
  }

  if (/\b(palm oil|palmolein|palm kernel|sodium palmate|huile de palme)\b/i.test(haystack)) {
    badges.push({ id: 'palm', label: 'Contains Palm Oil', tone: 'warning' });
  }

  const hasAddedSugarTerm =
    /\b(sugar|cane sugar|sucrose|high fructose|corn syrup|invert sugar|glucose syrup|liquid glucose|dextrose|maltose)\b/i.test(
      haystack
    ) && !/zero added sugar|no added sugar/i.test(haystack);
  const highSugarNutriment = typeof nutriments?.sugars === 'number' && nutriments.sugars > 12;
  if (category === 'food' && (hasAddedSugarTerm || highSugarNutriment)) {
    badges.push({ id: 'sugar', label: 'Added Sugar', tone: 'warning' });
  }

  if (category === 'food') {
    const isNonVeg = /\b(gelatin|gelatine|carmine|e120|egg|albumen|chicken|beef|pork|meat|fish|anchovy|prawn|shrimp|tallow)\b/i.test(
      haystack
    );
    if (isNonVeg) {
      badges.push({ id: 'diet-marker', label: 'Non-Veg Marker', tone: 'nonveg' });
    } else {
      badges.push({ id: 'diet-marker', label: 'Vegetarian (Green Dot)', tone: 'veg' });
    }
  }

  return badges;
}

/**
 * Direct ingredient string analyzer helper used by OCR & manual ingredient forms.
 */
export function analyzeIngredients(
  ingredientsText: string,
  options: {
    name?: string;
    brand?: string;
    category?: ProductCategory;
  } = {}
): SafetyAnalysisResult {
  const cleanText = ingredientsText.trim() || 'Not listed';
  const ingredientsList =
    cleanText !== 'Not listed'
      ? cleanText
          .split(/,|;|\n/)
          .map((s) => s.trim())
          .filter(Boolean)
      : [];

  return analyzeProductSafety({
    name: options.name || 'Scanned Label Product',
    brand: options.brand || 'Label OCR Scan',
    category: options.category || 'food',
    ingredientsText: cleanText,
    ingredientsList,
    allergens: [],
    additives: [],
    nutriments: {
      energyKcal: null,
      fat: null,
      saturatedFat: null,
      sugars: null,
      salt: null,
      proteins: null,
      fiber: null,
    },
  });
}
