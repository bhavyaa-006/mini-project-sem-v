import type {
  ProductAnalysis,
  ScanHistoryItem,
  UserProfile,
  HazardIngredient,
} from './types/api';

/**
 * Rich, realistic Indian Food Product: Amul Taaza Pasteurised Toned Milk
 * - Nutri-Score A, 92/100
 * - Compliant Legal Metrology with MRP ₹32, Net Qty 500ml, Expiry 25 Dec 2026,
 *   Manufacturer Gujarat Co-operative Milk Marketing Federation
 * - 1 minor added sugar note
 * - 2 cleaner alternatives
 */
export const mockFoodProduct: ProductAnalysis = {
  id: 'prod-amul-taaza-001',
  barcode: '8901262010058',
  name: 'Amul Taaza Pasteurised Toned Milk',
  brand: 'Amul',
  category: 'food',
  score: 92,
  ratingTier: 'excellent',
  ratingLabel: 'Excellent',
  nutriScore: 'A',
  sourceType: 'curated_demo',
  summary:
    'Fresh, pasteurised toned milk with excellent nutritional density. Naturally rich in bioavailable calcium, potassium, and essential proteins, processed under stringent FSSAI food safety norms with zero harmful chemical adulterants.',
  imageUrl:
    'https://images.unsplash.com/photo-1550583724-b2692b85b150?auto=format&fit=crop&w=800&q=80',
  ingredientsText:
    'Toned Milk, Vitamin A (Retinyl Acetate), Vitamin D2 (Ergocalciferol). Minimum 3.0% Milk Fat, Minimum 8.5% Milk SNF (Solids-Not-Fat).',
  ingredientsList: [
    'Toned Milk (3.0% Fat, 8.5% SNF)',
    'Fortified Vitamin A',
    'Fortified Vitamin D2',
  ],
  flaggedIngredients: [
    {
      name: 'Naturally Occurring Milk Sugars (Lactose ~4.7g/100ml)',
      hazardLevel: 'info',
      reason:
        'Contains naturally occurring milk sugar (lactose). No added refined cane sugars, high fructose corn syrup, or artificial sweeteners detected.',
      category: 'Carbohydrates & Sugars',
      scientificDetails:
        'Lactose has a low glycemic index (~46). Note for individuals with diagnosed lactose intolerance or sensitivity.',
      regulatoryStatus:
        'Compliant with FSSAI Food Safety and Standards (Food Products Standards and Food Additives) Regulations',
      dataSource: 'FSSAI Mandate / Codex',
      isVerified: true,
    },
  ],
  positivePoints: [
    'Excellent Nutri-Score A with minimal saturated fat (1.9g/100ml)',
    'High natural calcium content (125mg per 100ml)',
    'Zero artificial preservatives, emulsifiers, or synthetic colors',
    'Fortified with essential Vitamin A & Vitamin D2 as per FSSAI directives',
    'Pasteurised at 72°C to eliminate pathogenic microorganisms',
  ],
  negativePoints: [
    'Contains natural lactose (not suitable for severe lactose intolerance)',
  ],
  legalMetrology: {
    compliant: true,
    mrp: '₹32.00',
    netQuantity: '500ml',
    expiryDate: '25 Dec 2026',
    manufactureDate: '23 Dec 2026',
    batchNumber: 'BT-AMUL-500-24B',
    manufacturerName:
      'Gujarat Co-operative Milk Marketing Federation Ltd. (Amul)',
    manufacturerAddress:
      'Amul Dairy Road, Anand - 388001, Gujarat, India',
    consumerCareDetails:
      '1800-258-3333 | customercare@amul.coop | www.amul.com',
    countryOfOrigin: 'India',
    fssaiLicenseNumber: '10012021000071',
    missingFields: [],
    complianceScore: 100,
    notes:
      'Full compliance verified under Legal Metrology (Packaged Commodities) Rules, 2011 and FSSAI (Packaging & Labelling) Regulations.',
  },
  alternatives: [
    {
      id: 'alt-cd-001',
      name: 'Pure Desi Cow Milk',
      brand: 'Country Delight',
      category: 'food',
      score: 96,
      ratingTier: 'excellent',
      mrp: '₹42.00',
      netQuantity: '500ml',
      highlightReason:
        'Direct farm-to-doorstep raw chilled cow milk with pure A2 protein profile, zero reconstituted milk powder, and zero preservatives.',
      imageUrl:
        'https://images.unsplash.com/photo-1527153857715-3908f2ae5e81?auto=format&fit=crop&w=400&q=80',
    },
    {
      id: 'alt-ak-002',
      name: 'Organic Whole Cow Milk',
      brand: 'Akshayakalpa Organic',
      category: 'food',
      score: 98,
      ratingTier: 'excellent',
      mrp: '₹48.00',
      netQuantity: '500ml',
      highlightReason:
        'India’s first certified organic dairy from pasture-grazed cattle. 0 antibiotic residues, 0 synthetic hormones, untouched by human hands.',
      imageUrl:
        'https://images.unsplash.com/photo-1563636619-e9143da7973b?auto=format&fit=crop&w=400&q=80',
    },
  ],
  scannedAt: '2026-11-22T09:15:00Z',
  packVerified: true,
};

/**
 * Rich, realistic Indian Cosmetic Product: Herbal Silk Anti-Dandruff Shampoo
 * - Safety Score 38/100 (Poor / Risky)
 * - Non-Compliant missing expiry date
 * - Flags Sodium Laureth Sulfate and Methylparaben with skin irritation/endocrine warnings
 * - 2 sulfate-free alternatives
 */
export const mockCosmeticProduct: ProductAnalysis = {
  id: 'prod-herbal-silk-002',
  barcode: '8904005928114',
  name: 'Herbal Silk Anti-Dandruff Shampoo',
  brand: 'Herbal Silk',
  category: 'cosmetic',
  score: 38,
  safetyScore: 38,
  ratingTier: 'poor',
  ratingLabel: 'Poor / Risky',
  sourceType: 'curated_demo',
  summary:
    'High-risk cosmetic profile containing harsh sulfated surfactants and endocrine-disrupting alkyl paraben preservatives. Critically non-compliant with Legal Metrology laws due to complete omission of mandatory expiry and batch details on the outer carton.',
  imageUrl:
    'https://images.unsplash.com/photo-1535585209827-a15fcdbc4c2d?auto=format&fit=crop&w=800&q=80',
  ingredientsText:
    'Aqua, Sodium Laureth Sulfate, Cocamidopropyl Betaine, Dimethiconol, Zinc Pyrithione, Parfum, Methylparaben, Propylparaben, Sodium Chloride, Carbomer, CI 19140.',
  ingredientsList: [
    'Aqua (Purified Water)',
    'Sodium Laureth Sulfate (SLES)',
    'Cocamidopropyl Betaine',
    'Dimethiconol',
    'Zinc Pyrithione (1%)',
    'Parfum (Synthetic Fragrance)',
    'Methylparaben',
    'Propylparaben',
    'Sodium Chloride',
    'Carbomer',
    'CI 19140 (Tartrazine)',
  ],
  flaggedIngredients: [
    {
      name: 'Sodium Laureth Sulfate (SLES)',
      hazardLevel: 'high',
      reason:
        'Aggressive anionic surfactant known to cause acute scalp irritation, epidermal barrier degradation, and potential contamination with 1,4-Dioxane (a known human carcinogen).',
      category: 'Surfactant / Foaming Agent',
      scientificDetails:
        'Causes micro-inflammation in follicular roots and strips natural lipid ceramides. CIR Expert Panel advises stringent limits in prolonged contact formulas.',
      regulatoryStatus:
        'Restricted concentration in leave-on hair formulations in EU Cosmetic Annex III; Warning advised under BIS IS 7884.',
      dataSource: 'CIR Panel / BIS Standard',
      isVerified: true,
    },
    {
      name: 'Methylparaben',
      hazardLevel: 'high',
      reason:
        'Known endocrine disruptor with documented estrogen-receptor binding affinity. Linked to cellular alterations and contact hypersensitivity dermatitis.',
      category: 'Synthetic Preservative',
      scientificDetails:
        'Alkyl ester of p-hydroxybenzoic acid. Accumulates in dermal and glandular tissues over repetitive exposure.',
      regulatoryStatus:
        'Under strict surveillance by European SCCS; restricted in pediatric products and under review by CDSCO/BIS.',
      eNumber: 'INS 218',
      dataSource: 'EU SCCS / BIS Review',
      isVerified: true,
    },
    {
      name: 'CI 19140 (Tartrazine)',
      hazardLevel: 'moderate',
      reason:
        'Azo dye colorant associated with allergic contact dermatitis and heightened sensitivity in asthmatic individuals.',
      category: 'Synthetic Colorant',
      scientificDetails:
        'Potential histamine-release trigger upon follicular absorption.',
      regulatoryStatus: 'Restricted threshold in cosmetic colorants.',
      dataSource: 'General INCI / Unverified Threshold',
      isVerified: false,
    },
  ],
  positivePoints: [
    'Contains 1% Zinc Pyrithione (clinically proven anti-Malassezia agent)',
    'Secondary foam conditioning with Cocamidopropyl Betaine',
  ],
  negativePoints: [
    'Contains Sodium Laureth Sulfate (high skin irritation index)',
    'Contains Methylparaben (endocrine disruption & bioaccumulation concern)',
    'Contains synthetic undisclosed Parfum (potential fragrance allergens)',
    'Critical failure of Legal Metrology regulations (missing expiry date)',
  ],
  legalMetrology: {
    compliant: false,
    mrp: '₹249.00',
    netQuantity: '200ml',
    expiryDate: undefined, // Missing expiry date!
    manufactureDate: undefined,
    batchNumber: undefined,
    missingFields: [
      'Expiry Date / Best Before Date',
      'Batch Number / Lot Identification',
      'Date of Manufacture',
    ],
    manufacturerName: 'Silk Herbals Care India Pvt. Ltd.',
    manufacturerAddress:
      'Industrial Area Phase 2, Baddi, Solan - 173205, Himachal Pradesh, India',
    consumerCareDetails: 'care@silkhaircare.in | +91 98765 43210',
    countryOfOrigin: 'India',
    complianceScore: 35,
    notes:
      'CRITICAL VIOLATION: Packaged without mandatory Expiry Date, Manufacturing Date, and Batch Number in direct contravention of Rule 6 of Legal Metrology (Packaged Commodities) Rules, 2011 and Drugs & Cosmetics Rules, 1945.',
  },
  alternatives: [
    {
      id: 'alt-derma-001',
      name: '1% Salicylic Acid Anti-Dandruff Shampoo',
      brand: 'The Derma Co',
      category: 'cosmetic',
      score: 88,
      ratingTier: 'good',
      mrp: '₹349.00',
      netQuantity: '250ml',
      highlightReason:
        '100% Sulfate & Paraben Free formulation. Powered by Salicylic Acid & Zinc Pyrithione to gently exfoliate dry flakes without stripping the scalp barrier.',
      imageUrl:
        'https://images.unsplash.com/photo-1522337360788-8b13dee7a37e?auto=format&fit=crop&w=400&q=80',
    },
    {
      id: 'alt-bare-002',
      name: 'Expert Anti-Dandruff Scalp Shampoo',
      brand: 'Bare Anatomy',
      category: 'cosmetic',
      score: 93,
      ratingTier: 'excellent',
      mrp: '₹449.00',
      netQuantity: '250ml',
      highlightReason:
        'Clean beauty certified, sulfate-free & silicone-free. Powered by Piroctone Olamine & Salicylic Acid with 0 endocrine-disrupting chemicals.',
      imageUrl:
        'https://images.unsplash.com/photo-1608248597359-5980a375a065?auto=format&fit=crop&w=400&q=80',
    },
  ],
  scannedAt: '2026-11-22T10:05:00Z',
  packVerified: false,
};

/**
 * Rich, realistic Indian Food Product: Maggi 2-Minute Masala Noodles
 * - Barcode: 8901058852643
 * - Score: 48/100 (Mediocre), Nutri-Score D
 * - Flagged: Palm Oil, Flavour Enhancers (INS 635), High Sodium
 */
export const mockMaggiNoodles: ProductAnalysis = {
  id: 'prod-maggi-noodles-003',
  barcode: '8901058852643',
  name: 'Maggi 2-Minute Masala Instant Noodles',
  brand: 'Nestlé',
  category: 'food',
  score: 48,
  ratingTier: 'mediocre',
  ratingLabel: 'Mediocre',
  nutriScore: 'D',
  sourceType: 'curated_demo',
  summary:
    'Iconic instant noodles with high refined carbohydrates, palm oil, and substantial sodium content per serving. Contains flavour enhancers (INS 635) and acid regulators. Legal Metrology and FSSAI packaging guidelines are fully satisfied.',
  imageUrl:
    'https://images.unsplash.com/photo-1612927601601-6638404737ce?auto=format&fit=crop&w=800&q=80',
  ingredientsText:
    'Noodles: Refined Wheat Flour (Maida), Palm Oil, Iodised Salt, Wheat Gluten, Thickeners (508, 412), Acidity Regulators (501(i), 500(i)). Tastemaker: Hydrolysed Groundnut Protein, Mixed Spices (Onion Powder, Coriander, Chilli, Turmeric, Cumin, Aniseed, Fenugreek, Ginger, Black Pepper, Clove, Nutmeg, Cardamom), Noodle Powder, Sugar, Edible Starch, Flavour Enhancer (635), Palm Oil, Iodised Salt.',
  ingredientsList: [
    'Refined Wheat Flour (Maida)',
    'Palm Oil',
    'Iodised Salt',
    'Wheat Gluten',
    'Mineral Salt (INS 508)',
    'Guar Gum (INS 412)',
    'Acidity Regulators (INS 501i, 500i)',
    'Mixed Spices & Condiments',
    'Hydrolysed Groundnut (Peanut) Protein',
    'Sugar',
    'Flavour Enhancer (INS 635 / Disodium Ribonucleotides)',
  ],
  flaggedIngredients: [
    {
      name: 'Flavour Enhancer (INS 635 / Disodium 5\'-ribonucleotides)',
      hazardLevel: 'moderate',
      reason:
        'Synergistic nucleotide flavour enhancer frequently added with MSG. May cause gout flares in purine-sensitive individuals and allergic rash reactions.',
      category: 'Flavour Enhancer',
      scientificDetails:
        'Mixture of disodium inosinate and disodium guanylate. Metabolizes to uric acid.',
      regulatoryStatus: 'Approved additive under FSSAI with mandatory disclosure.',
      eNumber: 'INS 635',
      dataSource: 'FSSAI Mandate / Codex',
      isVerified: true,
    },
    {
      name: 'Refined Palm Oil',
      hazardLevel: 'moderate',
      reason:
        'High saturated fat lipid (~50% palmitic acid) linked to elevated LDL cholesterol and processed food footprint.',
      category: 'Fats & Oils',
      scientificDetails:
        'Thermal processing produces 3-MCPD esters under high industrial deodorization temperatures.',
      regulatoryStatus: 'Permitted edible oil under FSSAI Packaging & Labelling norms.',
      dataSource: 'Codex Alimentarius',
      isVerified: true,
    },
    {
      name: 'High Sodium (~820mg / serving)',
      hazardLevel: 'moderate',
      reason:
        'One serving provides over 41% of WHO daily recommended sodium threshold (2,000mg/day).',
      category: 'Nutritional Imbalance',
      scientificDetails:
        'Excess chronic intake contributes to arterial stiffness and hypertension.',
      regulatoryStatus: 'Mandatory sodium declaration under FSSAI (Labelling and Display) Regulations, 2020.',
      dataSource: 'FSSAI Front-of-Pack Guidelines',
      isVerified: true,
    },
  ],
  positivePoints: [
    'Fortified with Iron (15% RDA per pack)',
    'Quick preparation and hermetic moisture foil packaging',
  ],
  negativePoints: [
    'Nutri-Score D due to high sodium (1,170mg/100g) and saturated fat (6.8g/100g)',
    'High proportion of refined wheat flour (Maida) with minimal dietary fibre',
    'Contains INS 635 flavour enhancers',
  ],
  legalMetrology: {
    compliant: true,
    mrp: '₹14.00',
    netQuantity: '70g',
    expiryDate: '15 Oct 2026',
    manufactureDate: '15 Jan 2026',
    batchNumber: 'L-60150452AA',
    manufacturerName: 'Nestlé India Limited',
    manufacturerAddress: '100 / 101, World Trade Centre, Barakhamba Lane, New Delhi - 110001',
    consumerCareDetails: '1800-103-1947 | wecare@in.nestle.com | www.nestle.in',
    countryOfOrigin: 'India',
    fssaiLicenseNumber: '10012011000168',
    missingFields: [],
    complianceScore: 100,
    notes: 'Fully compliant with Legal Metrology (Packaged Commodities) Rules, 2011 and FSSAI Front-of-Pack requirements.',
  },
  alternatives: [
    {
      id: 'alt-sf-003',
      name: 'Foxtail & Little Millet Noodles',
      brand: 'Slurrp Farm',
      category: 'food',
      score: 89,
      ratingTier: 'good',
      mrp: '₹55.00',
      netQuantity: '192g',
      highlightReason:
        'Not fried, 0% Maida, 0% Palm Oil, 100% whole grain millets with all-natural spice mix and zero artificial flavour enhancers.',
      imageUrl:
        'https://images.unsplash.com/photo-1569718212165-3a8278d5f624?auto=format&fit=crop&w=400&q=80',
    },
    {
      id: 'alt-wg-004',
      name: 'Oats & Dal Instant Masala Noodles',
      brand: 'WickedGud',
      category: 'food',
      score: 91,
      ratingTier: 'excellent',
      mrp: '₹40.00',
      netQuantity: '70g',
      highlightReason:
        '100% Maida free, steamed not fried, rich in lentil proteins and dietary fibre with 40% less sodium.',
      imageUrl:
        'https://images.unsplash.com/photo-1552611052-33e04de081de?auto=format&fit=crop&w=400&q=80',
    },
  ],
  scannedAt: '2026-11-23T08:30:00Z',
  packVerified: true,
};

/**
 * Rich, realistic Indian Food Product: Tata Salt Vacuum Evaporated Iodised Salt
 * - Barcode: 8901072000028
 * - Score: 85/100 (Excellent), Nutri-Score B
 * - High purity, fortified with Potassium Iodate, minimal additives
 */
export const mockTataSalt: ProductAnalysis = {
  id: 'prod-tata-salt-004',
  barcode: '8901072000028',
  name: 'Tata Salt Vacuum Evaporated Iodised Salt',
  brand: 'Tata Salt',
  category: 'food',
  score: 85,
  ratingTier: 'excellent',
  ratingLabel: 'Excellent',
  nutriScore: 'B',
  sourceType: 'curated_demo',
  summary:
    'India\'s leading vacuum-evaporated iodised edible salt. High purity sodium chloride (>99.5%) fortified with Potassium Iodate as mandated by the National Iodine Deficiency Disorders Control Programme (NIDDCP). Fully compliant with PCR 2011.',
  imageUrl:
    'https://images.unsplash.com/photo-1518110925495-5fe2fda0442c?auto=format&fit=crop&w=800&q=80',
  ingredientsText:
    'Edible Common Salt, Permitted Anti-caking Agent (INS 536), Potassium Iodate (Iodine content not less than 15 ppm at retail level).',
  ingredientsList: [
    'Vacuum Evaporated Edible Common Salt (NaCl > 99.5%)',
    'Potassium Iodate (Fortificant, 30 ppm at manufacturing)',
    'Anticaking Agent (INS 536 / Potassium Ferrocyanide < 10 mg/kg)',
  ],
  flaggedIngredients: [
    {
      name: 'Potassium Ferrocyanide (INS 536)',
      hazardLevel: 'low',
      reason:
        'Approved food-grade anticaking agent to ensure free-flowing salt crystals. Bound iron-cyanide complex with exceptionally high thermal stability; nontoxic at statutory levels (<10 ppm).',
      category: 'Food Additive / Anticaking',
      scientificDetails:
        'LD50 > 3000 mg/kg in clinical studies. Dissociation into free cyanide does not occur within human digestive physiological pH.',
      regulatoryStatus: 'Permitted under FSSAI Standards Section 2.9.30 (maximum limit 10 mg/kg).',
      eNumber: 'INS 536',
      dataSource: 'FSSAI / Codex Alimentarius',
      isVerified: true,
    },
    {
      name: 'Potassium Iodate (Fortificant)',
      hazardLevel: 'info',
      reason:
        'Mandatory statutory micronutrient fortification to prevent goitre, cognitive impairment, and iodine deficiency disorders.',
      category: 'Micronutrient Fortificant',
      regulatoryStatus: 'Mandatory under FSSAI Section 2.9.30 for direct human consumption.',
      dataSource: 'FSSAI Statutory Mandate',
      isVerified: true,
    },
  ],
  positivePoints: [
    'Vacuum evaporated refining delivers >99.5% pure NaCl with zero insoluble impurities',
    'Guaranteed 15 ppm minimum iodine at retail distribution',
    'Clean label with minimal processing additives',
  ],
  negativePoints: [
    'Pure sodium chloride requires moderation for individuals with sodium-sensitive hypertension',
  ],
  legalMetrology: {
    compliant: true,
    mrp: '₹28.00',
    netQuantity: '1 kg',
    expiryDate: '30 Nov 2027',
    manufactureDate: '01 Nov 2025',
    batchNumber: 'TS-25-11-K4',
    manufacturerName: 'Tata Consumer Products Limited',
    manufacturerAddress: '1, Bishop Lefroy Road, Kolkata, West Bengal - 700020',
    consumerCareDetails: '1800-345-1720 | care@tataconsumer.com | www.tataconsumer.com',
    countryOfOrigin: 'India',
    fssaiLicenseNumber: '10014031001025',
    missingFields: [],
    complianceScore: 100,
    notes: 'Meets both BIS IS 7224 and Legal Metrology (Packaged Commodities) Rules, 2011 declarations.',
  },
  alternatives: [
    {
      id: 'alt-aash-005',
      name: 'Himalayan Pink Rock Salt',
      brand: 'Aashirvaad',
      category: 'food',
      score: 92,
      ratingTier: 'excellent',
      mrp: '₹95.00',
      netQuantity: '1 kg',
      highlightReason:
        'Naturally mined rock salt crystals containing 84+ trace minerals with zero anti-caking additives or chemical bleaching.',
      imageUrl:
        'https://images.unsplash.com/photo-1626200419199-391ae4be7a41?auto=format&fit=crop&w=400&q=80',
    },
    {
      id: 'alt-tata-lite-006',
      name: 'Tata Salt SuperLite (Low Sodium)',
      brand: 'Tata Salt',
      category: 'food',
      score: 94,
      ratingTier: 'excellent',
      mrp: '₹60.00',
      netQuantity: '1 kg',
      highlightReason:
        'Specially formulated 30% reduced sodium formulation with potassium chloride balance, clinically recommended for blood pressure management.',
      imageUrl:
        'https://images.unsplash.com/photo-1518110925495-5fe2fda0442c?auto=format&fit=crop&w=400&q=80',
    },
  ],
  scannedAt: '2026-11-23T11:20:00Z',
  packVerified: true,
};

/**
 * Rich, realistic Indian Cosmetic Product: Himalaya Purifying Neem Face Wash
 * - Barcode: 8901138834418
 * - Score: 72/100 (Good), Safety Score 72
 * - Soap-free herbal wash, mild preservatives, CDSCO compliant
 */
export const mockHimalayaNeem: ProductAnalysis = {
  id: 'prod-himalaya-neem-005',
  barcode: '8901138834418',
  name: 'Himalaya Purifying Neem Face Wash',
  brand: 'Himalaya Herbals',
  category: 'cosmetic',
  score: 72,
  safetyScore: 72,
  ratingTier: 'good',
  ratingLabel: 'Good',
  sourceType: 'curated_demo',
  summary:
    'Herbal soap-free facial formulation enriched with Neem (Azadirachta Indica) and Turmeric (Curcuma Longa). Gentle on oily/acne-prone skin with moderate safety profile. Contains phenoxyethanol preservative and mild surfactant base. Fully compliant packaging.',
  imageUrl:
    'https://images.unsplash.com/photo-1556228720-195a672e8a03?auto=format&fit=crop&w=800&q=80',
  ingredientsText:
    'Aqua, Ammonium Lauryl Sulfate, Melia Azadirachta Leaf Extract (Neem), Curcuma Longa Rhizome Extract (Turmeric), Cocamidopropyl Betaine, Sodium Cocoyl Glutamate, Phenoxyethanol, Sodium Metabisulfite, Fragrance, Disodium EDTA, CI 19140, CI 42090.',
  ingredientsList: [
    'Aqua (Purified Water)',
    'Ammonium Lauryl Sulfate',
    'Melia Azadirachta (Neem) Leaf Extract',
    'Curcuma Longa (Turmeric) Rhizome Extract',
    'Cocamidopropyl Betaine',
    'Sodium Cocoyl Glutamate',
    'Phenoxyethanol',
    'Sodium Metabisulfite',
    'Parfum (Fragrance)',
    'Disodium EDTA',
    'CI 19140 (Tartrazine)',
    'CI 42090 (Brilliant Blue)',
  ],
  flaggedIngredients: [
    {
      name: 'Phenoxyethanol',
      hazardLevel: 'moderate',
      reason:
        'Broad-spectrum synthetic glycol ether preservative. May induce contact dermatitis and ocular irritation in sensitive skin.',
      category: 'Preservative',
      scientificDetails:
        'Restricted to maximum 1.0% in cosmetic formulations by the European SCCS and CDSCO.',
      regulatoryStatus: 'Compliant under BIS IS 4707 (Part 2) maximum allowable limit.',
      dataSource: 'EU SCCS / BIS IS 4707',
      isVerified: true,
    },
    {
      name: 'CI 19140 & CI 42090 (Synthetic Dyes)',
      hazardLevel: 'low',
      reason:
        'Synthetic colorants used for cosmetic green tint. Low irritation risk in wash-off cleansers, but flagged for reactive contact dermatitis.',
      category: 'Colorant',
      regulatoryStatus: 'Permitted cosmetic colorants under Indian Drugs and Cosmetics Rules.',
      dataSource: 'BIS IS 4707',
      isVerified: true,
    },
    {
      name: 'Sodium Metabisulfite',
      hazardLevel: 'low',
      reason:
        'Antioxidant stabilizer. Can cause allergic reactions in sulfite-sensitive individuals.',
      category: 'Antioxidant',
      eNumber: 'INS 223',
      dataSource: 'INCI / CIR Review',
      isVerified: true,
    },
  ],
  positivePoints: [
    '100% Soap-free formulation prevents harsh alkaline skin barrier stripping',
    'Contains genuine botanical extracts of organic Neem and Turmeric',
    'Dermatologically tested and non-comedogenic',
  ],
  negativePoints: [
    'Contains Ammonium Lauryl Sulfate (mildly stripping compared to amino-acid cleansers)',
    'Contains synthetic fragrance and synthetic colorants CI 19140 & CI 42090',
  ],
  legalMetrology: {
    compliant: true,
    mrp: '₹165.00',
    netQuantity: '100 ml',
    expiryDate: '10 Sep 2027',
    manufactureDate: '15 Sep 2024',
    batchNumber: 'HIM-NF-942',
    manufacturerName: 'The Himalaya Drug Company',
    manufacturerAddress: 'Makali, Bengaluru - 562162, Karnataka, India',
    consumerCareDetails: '1800-208-1930 | contactus@himalayawellness.com | www.himalayawellness.in',
    countryOfOrigin: 'India',
    fssaiLicenseNumber: undefined,
    missingFields: [],
    complianceScore: 100,
    notes: 'Complies with CDSCO cosmetic labelling standards and Legal Metrology (Packaged Commodities) Rules, 2011.',
  },
  alternatives: [
    {
      id: 'alt-plum-007',
      name: 'Green Tea Pore Cleansing Face Wash',
      brand: 'Plum Goodness',
      category: 'cosmetic',
      score: 90,
      ratingTier: 'excellent',
      mrp: '₹345.00',
      netQuantity: '100 ml',
      highlightReason:
        '100% Vegan, SLS-free, Phthalate-free, and Paraben-free. Features gentle cellulose beads and natural antioxidant green tea extract.',
      imageUrl:
        'https://images.unsplash.com/photo-1556228720-195a672e8a03?auto=format&fit=crop&w=400&q=80',
    },
    {
      id: 'alt-fe-008',
      name: 'Delicate Facial Cleanser Kashmiri Saffron & Neem',
      brand: 'Forest Essentials',
      category: 'cosmetic',
      score: 95,
      ratingTier: 'excellent',
      mrp: '₹425.00',
      netQuantity: '50 ml',
      highlightReason:
        'Ayurvedic cold-pressed botanical oils, organic honey, and hand-harvested Kashmiri saffron. 0 synthetic dyes, 0 petrochemicals.',
      imageUrl:
        'https://images.unsplash.com/photo-1608248597359-5980a375a065?auto=format&fit=crop&w=400&q=80',
    },
  ],
  scannedAt: '2026-11-23T14:10:00Z',
  packVerified: true,
};

/**
 * Array of 5 curated mock products for search and lookup.
 */
export const mockProducts: ProductAnalysis[] = [
  mockFoodProduct,
  mockCosmeticProduct,
  mockMaggiNoodles,
  mockTataSalt,
  mockHimalayaNeem,
];

/**
 * Local catalog of curated popular Indian products for 0ms instant autocomplete.
 */
export const popularProducts: ProductAnalysis[] = mockProducts.map((p) => ({
  ...p,
  source: p.source || 'SafeScan Demo',
  image: p.image || p.imageUrl,
}));

/**
 * 18+ Comprehensive Indian & Global Hazard Ingredients for Admin Catalog
 */
export const initialHazardIngredients: HazardIngredient[] = [
  {
    id: 'haz-001',
    name: 'Sodium Laureth Sulfate (SLES)',
    aliases: ['SLES', 'Sodium Lauryl Ether Sulfate', 'Sulfated Ethoxylated Alcohol'],
    category: 'cosmetic',
    hazardLevel: 'high',
    regulatorySource: 'CIR / BIS IS 7884',
    reason: 'Aggressive anionic surfactant causing scalp irritation, lipid barrier breakdown, and 1,4-Dioxane risk.',
    scientificDetails: 'Alters cutaneous barrier permeability, strips natural ceramides from hair follicles.',
  },
  {
    id: 'haz-002',
    name: 'Methylparaben',
    aliases: ['Methyl 4-hydroxybenzoate', 'E218', 'Nipagin M'],
    category: 'cosmetic',
    hazardLevel: 'high',
    regulatorySource: 'EU SCCS / CDSCO',
    reason: 'Estrogenic endocrine disruptor; bioaccumulates in glandular tissues and induces hypersensitivity.',
    eNumber: 'INS 218',
    scientificDetails: 'Demonstrates estrogen receptor alpha (ERα) binding in clinical tissue biopsies.',
  },
  {
    id: 'haz-003',
    name: 'Propylparaben',
    aliases: ['Propyl 4-hydroxybenzoate', 'E216', 'Nipasol'],
    category: 'cosmetic',
    hazardLevel: 'high',
    regulatorySource: 'CIR / EU Annex V',
    reason: 'Longer alkyl chain paraben linked to hormone disruption and reproductive toxicity.',
    eNumber: 'INS 216',
    scientificDetails: 'Reproductive endocrine disruptor banned in diaper area leave-on products in EU.',
  },
  {
    id: 'haz-004',
    name: 'Tartrazine (CI 19140 / Yellow 5)',
    aliases: ['FD&C Yellow No. 5', 'E102', 'Acid Yellow 23'],
    category: 'food',
    hazardLevel: 'moderate',
    regulatorySource: 'FSSAI / US FDA',
    reason: 'Synthetic azo dye known to trigger hyperactivity in children and severe urticaria in asthmatics.',
    eNumber: 'INS 102',
    scientificDetails: 'Promotes histamine release in sensitized individuals; subject to warning label in EU.',
  },
  {
    id: 'haz-005',
    name: 'Titanium Dioxide (E171 / CI 77891)',
    aliases: ['Titania', 'E171', 'Pigment White 6'],
    category: 'food',
    hazardLevel: 'high',
    regulatorySource: 'EU EFSA / FSSAI Review',
    reason: 'Nanoparticle accumulation in intestinal mucosa; classified as no longer safe as a food additive by EFSA.',
    eNumber: 'INS 171',
    scientificDetails: 'Evidence of genotoxicity through DNA strand breaks in gastrointestinal tract.',
  },
  {
    id: 'haz-006',
    name: 'Potassium Bromate',
    aliases: ['E924a', 'Bromated Flour Additive'],
    category: 'food',
    hazardLevel: 'high',
    regulatorySource: 'FSSAI Banned (2016)',
    reason: 'Recognized Group 2B carcinogen; completely banned by FSSAI for use in bakery and flour processing.',
    eNumber: 'INS 924a',
    scientificDetails: 'Potent oxidative agent inducing renal cell tumors and cellular chromosomal aberrations.',
  },
  {
    id: 'haz-007',
    name: 'Monosodium Glutamate (MSG)',
    aliases: ['MSG', 'E621', 'Sodium Glutamate', 'Ajinomoto'],
    category: 'food',
    hazardLevel: 'moderate',
    regulatorySource: 'FSSAI Standard Regulations',
    reason: 'High excitotoxin causing headache, flushing, and sweating in glutamate-sensitive individuals.',
    eNumber: 'INS 621',
    scientificDetails: 'Overstimulates glutamate NMDA receptors; prohibited in food infant formulations.',
  },
  {
    id: 'haz-008',
    name: 'High Fructose Corn Syrup (HFCS)',
    aliases: ['Glucose-Fructose Syrup', 'Isoglucose', 'HFCS-55'],
    category: 'food',
    hazardLevel: 'moderate',
    regulatorySource: 'Codex Alimentarius / WHO',
    reason: 'Bypasses hepatic insulin signaling, driving non-alcoholic fatty liver disease (NAFLD) and insulin resistance.',
    scientificDetails: 'Accelerates de novo lipogenesis directly in hepatocytes.',
  },
  {
    id: 'haz-009',
    name: 'Partially Hydrogenated Palm Oil',
    aliases: ['Industrial Trans Fat', 'Hydrogenated Vegetable Oil', 'Vanaspati'],
    category: 'food',
    hazardLevel: 'high',
    regulatorySource: 'WHO REPLACE / FSSAI (max 2%)',
    reason: 'Primary dietary contributor to coronary artery disease, elevated LDL cholesterol, and vascular inflammation.',
    scientificDetails: 'Induces systemic arterial endothelial dysfunction and suppresses anti-inflammatory HDL.',
  },
  {
    id: 'haz-010',
    name: 'Aspartame',
    aliases: ['E951', 'NutraSweet', 'Equal', 'APM'],
    category: 'food',
    hazardLevel: 'moderate',
    regulatorySource: 'WHO IARC Group 2B / FSSAI',
    reason: 'Artificial non-saccharide sweetener categorized as possibly carcinogenic to humans by WHO IARC in 2023.',
    eNumber: 'INS 951',
    scientificDetails: 'Metabolizes into phenylalanine, aspartic acid, and free methanol in the gut.',
  },
  {
    id: 'haz-011',
    name: 'Butylated Hydroxytoluene (BHT)',
    aliases: ['E321', 'BHT Preservative', '2,6-di-tert-butyl-4-methylphenol'],
    category: 'cosmetic',
    hazardLevel: 'moderate',
    regulatorySource: 'CIR / FSSAI Guidelines',
    reason: 'Synthetic phenolic antioxidant suspected of hepatic strain and endocrine perturbation.',
    eNumber: 'INS 321',
    scientificDetails: 'Shows weak estrogenic activity and pulmonary tissue toxic accumulation in animal bioassays.',
  },
  {
    id: 'haz-012',
    name: 'DMDM Hydantoin',
    aliases: ['Formaldehyde Releaser', 'Glydant', 'Dimethylol Dimethyl Hydantoin'],
    category: 'cosmetic',
    hazardLevel: 'high',
    regulatorySource: 'EU SCCS / INCI Standard',
    reason: 'Slow-releasing formaldehyde preservative; high sensitization rate leading to chronic eczema.',
    scientificDetails: 'Releases free aqueous formaldehyde to inhibit bacteria, triggering severe type IV allergic reactions.',
  },
  {
    id: 'haz-013',
    name: 'Triclosan',
    aliases: ['TCS', '5-chloro-2-(2,4-dichlorophenoxy)phenol', 'Irgasan'],
    category: 'cosmetic',
    hazardLevel: 'high',
    regulatorySource: 'US FDA Banned / BIS IS 4011',
    reason: 'Antibacterial agent linked to antibiotic resistance, thyroid disruption, and bioaccumulation in aquatic life.',
    scientificDetails: 'Perturbs thyroid hormone receptor and deiodinase activity; banned in OTC antiseptic soaps.',
  },
  {
    id: 'haz-014',
    name: 'Oxybenzone (Benzophenone-3)',
    aliases: ['BP-3', '2-hydroxy-4-methoxybenzophenone', 'Uvinul M40'],
    category: 'cosmetic',
    hazardLevel: 'high',
    regulatorySource: 'Hawaii Reef Act / CIR',
    reason: 'Chemical sunscreen filter absorbing deeply into bloodstream; toxic to coral marine ecosystems and endocrine systems.',
    scientificDetails: 'Detected in 96% of human urine samples; induces coral bleaching at parts-per-trillion levels.',
  },
  {
    id: 'haz-015',
    name: 'Synthetic Fragrance (Parfum)',
    aliases: ['Parfum', 'Fragrance Oil', 'Aroma Blend'],
    category: 'cosmetic',
    hazardLevel: 'moderate',
    regulatorySource: 'IFRA / INCI Standards',
    reason: 'Proprietary cocktail frequently concealing undisclosed phthalates (DEP) and contact allergens.',
    scientificDetails: 'Top cause of cosmetic contact allergy, containing known sensitizers like citral, linalool, and limonene.',
  },
  {
    id: 'haz-016',
    name: 'Sodium Benzoate',
    aliases: ['E211', 'Benzoate of Soda'],
    category: 'food',
    hazardLevel: 'moderate',
    regulatorySource: 'FSSAI Food Additives Rule',
    reason: 'When combined with Ascorbic Acid (Vitamin C), forms Benzene—a known Class 1 human carcinogen.',
    eNumber: 'INS 211',
    scientificDetails: 'Decarboxylation reaction catalyzed by heat and UV light generates trace benzene.',
  },
  {
    id: 'haz-017',
    name: 'Dimethicone (Polydimethylsiloxane)',
    aliases: ['PDMS', 'Dimethicone Copolyol', 'Silicone Oil'],
    category: 'cosmetic',
    hazardLevel: 'low',
    regulatorySource: 'EU REACH / INCI',
    reason: 'Non-biodegradable synthetic occlusive coating scalp pores and causing persistent environmental persistence.',
    scientificDetails: 'High molecular weight siloxane resisting wastewater biodegradation; traps follicular sebum.',
  },
  {
    id: 'haz-018',
    name: 'Coal Tar Dyes (CI 77266 / D&C Black No. 2)',
    aliases: ['Carbon Black', 'CI 77266', 'Acetylene Black'],
    category: 'cosmetic',
    hazardLevel: 'high',
    regulatorySource: 'US FDA / CIR Panel',
    reason: 'Heavy-hydrocarbon byproduct containing polycyclic aromatic hydrocarbons (PAHs) with carcinogenic potential.',
    scientificDetails: 'Contaminated with trace benzo[a]pyrene unless purified under rigorous FDA carbon black criteria.',
  },
];

/**
 * Scan history starts empty for fresh sessions (real user scans populate localStorage).
 */
export const mockScanHistory: ScanHistoryItem[] = [];

/**
 * Realistic default user profile with personal health allergen sensitivities
 */
export const mockUserProfile: UserProfile = {
  id: 'usr-indian-health-01',
  name: 'ABC',
  email: 'abc@safescan.ai',
  avatar:
    'https://images.unsplash.com/photo-1534528741775-53994a69daeb?auto=format&fit=crop&w=200&q=80',
  role: 'user',
  skinType: 'Scalp-Sensitive & Allergy-Prone',
  dietaryPreferences: ['Vegetarian (Green Dot)', 'Sugar-Conscious', 'High Calcium'],
  allergies: [
    'Sulfates (SLES / SLS)',
    'Parabens (Methyl / Propyl)',
    'Artificial Azo Dyes (CI 19140)',
  ],
  scansCount: 42,
  savedAlternativesCount: 14,
  createdAt: '2026-08-15T00:00:00Z',
};
