import type { StrictlyTypedAlternative } from '../utils/categoryMatcher';

/**
 * Curated Safer Alternatives Catalog strictly partitioned by CanonicalProductCategory.
 */
export const SAFER_ALTERNATIVES_CATALOG: StrictlyTypedAlternative[] = [
  // 1. instant_noodles
  {
    id: 'alt-sf-noodles-01',
    canonicalCategory: 'instant_noodles',
    name: 'Foxtail & Little Millet Instant Noodles',
    brand: 'Slurrp Farm',
    category: 'food',
    score: 89,
    safetyScore: 89,
    ratingTier: 'excellent',
    mrp: '₹55.00',
    netQuantity: '192g',
    highlightReason:
      'Steamed whole-grain millets with 0% Maida, 0% Palm Oil, and no INS 635 flavour enhancers.',
    imageUrl:
      'https://images.unsplash.com/photo-1569718212165-3a8278d5f624?auto=format&fit=crop&w=400&q=80',
  },
  {
    id: 'alt-wg-noodles-02',
    canonicalCategory: 'instant_noodles',
    name: 'Oats & Dal Instant Masala Noodles',
    brand: 'WickedGud',
    category: 'food',
    score: 91,
    safetyScore: 91,
    ratingTier: 'excellent',
    mrp: '₹40.00',
    netQuantity: '70g',
    highlightReason:
      'Not fried, high lentil protein & dietary fibre with ~40% less sodium than regular masala noodles.',
    imageUrl:
      'https://images.unsplash.com/photo-1552611052-33e04de081de?auto=format&fit=crop&w=400&q=80',
  },

  // 2. spreads_jams
  {
    id: 'alt-pintola-spread-01',
    canonicalCategory: 'spreads_jams',
    name: 'Unsweetened Dark Chocolate Almond Spread',
    brand: 'Pintola',
    category: 'food',
    score: 88,
    safetyScore: 88,
    ratingTier: 'excellent',
    mrp: '₹399.00',
    netQuantity: '350g',
    highlightReason:
      '0% Palm Oil and 0% refined white sugar; crafted from roasted almonds and natural dark cocoa.',
    imageUrl:
      'https://images.unsplash.com/photo-1511381939415-e44015466834?auto=format&fit=crop&w=400&q=80',
  },
  {
    id: 'alt-twt-spread-02',
    canonicalCategory: 'spreads_jams',
    name: 'Clean Dark Cocoa Hazelnut Spread',
    brand: 'The Whole Truth',
    category: 'food',
    score: 92,
    safetyScore: 92,
    ratingTier: 'excellent',
    mrp: '₹449.00',
    netQuantity: '250g',
    highlightReason:
      'Sweetened lightly with dates, 0% palm oil, 0% emulsifiers, and higher roasted hazelnut density.',
    imageUrl:
      'https://images.unsplash.com/photo-1606312619070-d48b4c652a52?auto=format&fit=crop&w=400&q=80',
  },

  // 3. biscuits_cookies
  {
    id: 'alt-ef-biscuit-01',
    canonicalCategory: 'biscuits_cookies',
    name: 'Whole-Wheat Ragi & Almond Jaggery Cookies',
    brand: 'Early Foods',
    category: 'food',
    score: 86,
    safetyScore: 86,
    ratingTier: 'excellent',
    mrp: '₹195.00',
    netQuantity: '150g',
    highlightReason:
      '100% Maida-free, 0% Palm Oil, and naturally sweetened with unrefined organic jaggery.',
    imageUrl:
      'https://images.unsplash.com/photo-1558961363-fa8fdf82db35?auto=format&fit=crop&w=400&q=80',
  },
  {
    id: 'alt-sf-biscuit-02',
    canonicalCategory: 'biscuits_cookies',
    name: 'Millet & Oats Digestive Biscuits',
    brand: 'Slurrp Farm',
    category: 'food',
    score: 84,
    safetyScore: 84,
    ratingTier: 'excellent',
    mrp: '₹120.00',
    netQuantity: '150g',
    highlightReason:
      'Zero industrial trans fats, zero palmolein oil, and high whole-grain dietary fibre.',
    imageUrl:
      'https://images.unsplash.com/photo-1499636136210-6f4ee915583e?auto=format&fit=crop&w=400&q=80',
  },

  // 4. chips_namkeen
  {
    id: 'alt-ty-chips-01',
    canonicalCategory: 'chips_namkeen',
    name: 'Baked Multigrain Rice & Millet Chips',
    brand: 'Too Yumm!',
    category: 'food',
    score: 78,
    safetyScore: 78,
    ratingTier: 'excellent',
    mrp: '₹30.00',
    netQuantity: '45g',
    highlightReason:
      'Baked instead of deep-fried in palm oil; 40% lower saturated fat.',
    imageUrl:
      'https://images.unsplash.com/photo-1566478989037-eec170784d0b?auto=format&fit=crop&w=400&q=80',
  },

  // 5. chocolates_confectionery
  {
    id: 'alt-twt-choc-01',
    canonicalCategory: 'chocolates_confectionery',
    name: '70% Dark Fruit & Nut Clean Chocolate Bar',
    brand: 'The Whole Truth',
    category: 'food',
    score: 86,
    safetyScore: 86,
    ratingTier: 'excellent',
    mrp: '₹249.00',
    netQuantity: '80g',
    highlightReason:
      'Only 3 clean ingredients (cocoa, dates, nuts) with zero palm oil, zero refined sugar, and zero soy lecithin.',
    imageUrl:
      'https://images.unsplash.com/photo-1548907040-4baa42d10919?auto=format&fit=crop&w=400&q=80',
  },
  {
    id: 'alt-amul-choc-02',
    canonicalCategory: 'chocolates_confectionery',
    name: 'Single Origin 75% Bitter Dark Chocolate',
    brand: 'Amul',
    category: 'food',
    score: 84,
    safetyScore: 84,
    ratingTier: 'excellent',
    mrp: '₹120.00',
    netQuantity: '125g',
    highlightReason:
      'High polyphenol cocoa solids with significantly less sugar than standard milk/wafer chocolate bars.',
    imageUrl:
      'https://images.unsplash.com/photo-1606312619070-d48b4c652a52?auto=format&fit=crop&w=400&q=80',
  },

  // 6. beverages_juices
  {
    id: 'alt-raw-bev-01',
    canonicalCategory: 'beverages_juices',
    name: '100% Cold-Pressed Tender Coconut Water',
    brand: 'Raw Pressery',
    category: 'food',
    score: 92,
    safetyScore: 92,
    ratingTier: 'excellent',
    mrp: '₹65.00',
    netQuantity: '200ml',
    highlightReason:
      'Zero added refined sugar, zero phosphoric acid, and zero sodium benzoate preservative.',
    imageUrl:
      'https://images.unsplash.com/photo-1556679343-c7306c1976bc?auto=format&fit=crop&w=400&q=80',
  },

  // 7. face_wash_cleanser
  {
    id: 'alt-plum-fw-01',
    canonicalCategory: 'face_wash_cleanser',
    name: 'Green Tea Pore Cleansing Face Wash',
    brand: 'Plum Goodness',
    category: 'cosmetic',
    score: 90,
    safetyScore: 90,
    ratingTier: 'excellent',
    mrp: '₹345.00',
    netQuantity: '100ml',
    highlightReason:
      'SLS-free, Paraben-free, and Phthalate-free gentle gel cleanser enriched with antioxidant green tea.',
    imageUrl:
      'https://images.unsplash.com/photo-1556228720-195a672e8a03?auto=format&fit=crop&w=400&q=80',
  },
  {
    id: 'alt-min-fw-02',
    canonicalCategory: 'face_wash_cleanser',
    name: '2% Salicylic Acid + LHA Gentle Cleanser',
    brand: 'Minimalist',
    category: 'cosmetic',
    score: 92,
    safetyScore: 92,
    ratingTier: 'excellent',
    mrp: '₹299.00',
    netQuantity: '100ml',
    highlightReason:
      '100% Fragrance-free, Sulfate-free, and Dye-free non-comedogenic facial cleanser.',
    imageUrl:
      'https://images.unsplash.com/photo-1620916566398-39f1143ab7be?auto=format&fit=crop&w=400&q=80',
  },

  // 8. shampoo_haircare
  {
    id: 'alt-derma-shampoo-01',
    canonicalCategory: 'shampoo_haircare',
    name: '1% Salicylic Acid Sulfate-Free Shampoo',
    brand: 'The Derma Co',
    category: 'cosmetic',
    score: 88,
    safetyScore: 88,
    ratingTier: 'excellent',
    mrp: '₹349.00',
    netQuantity: '250ml',
    highlightReason:
      '100% SLS/SLES & Paraben free scalp cleanser that exfoliates flakes without barrier irritation.',
    imageUrl:
      'https://images.unsplash.com/photo-1522337360788-8b13dee7a37e?auto=format&fit=crop&w=400&q=80',
  },
  {
    id: 'alt-bare-shampoo-02',
    canonicalCategory: 'shampoo_haircare',
    name: 'Expert Anti-Dandruff Gentle Scalp Shampoo',
    brand: 'Bare Anatomy',
    category: 'cosmetic',
    score: 93,
    safetyScore: 93,
    ratingTier: 'excellent',
    mrp: '₹449.00',
    netQuantity: '250ml',
    highlightReason:
      'Sulfate-free, paraben-free, and silicone-free cleanser powered by Piroctone Olamine.',
    imageUrl:
      'https://images.unsplash.com/photo-1608248597359-5980a375a065?auto=format&fit=crop&w=400&q=80',
  },

  // 9. soap_bodywash
  {
    id: 'alt-sebamed-soap-01',
    canonicalCategory: 'soap_bodywash',
    name: 'pH 5.5 Cleansing Bar (Soap & Alkali Free)',
    brand: 'Sebamed',
    category: 'cosmetic',
    score: 91,
    safetyScore: 91,
    ratingTier: 'excellent',
    mrp: '₹215.00',
    netQuantity: '100g',
    highlightReason:
      'Maintains natural skin acid mantle pH 5.5 with zero parabens or harsh alkali.',
    imageUrl:
      'https://images.unsplash.com/photo-1600857544200-b2f666a9a2ec?auto=format&fit=crop&w=400&q=80',
  },

  // 10. moisturizer_sunscreen
  {
    id: 'alt-min-moist-01',
    canonicalCategory: 'moisturizer_sunscreen',
    name: 'Ceramides 0.3% + Madecassoside Barrier Cream',
    brand: 'Minimalist',
    category: 'cosmetic',
    score: 93,
    safetyScore: 93,
    ratingTier: 'excellent',
    mrp: '₹399.00',
    netQuantity: '50g',
    highlightReason:
      'Fragrance-free, paraben-free, and non-comedogenic skin barrier repair formula.',
    imageUrl:
      'https://images.unsplash.com/photo-1570194065650-d99fb4b8ccb0?auto=format&fit=crop&w=400&q=80',
  },
  {
    id: 'alt-reequil-spf-02',
    canonicalCategory: 'moisturizer_sunscreen',
    name: 'Ultra Matte Dry Touch Silicone-Free Sunscreen Gel SPF 50',
    brand: "Re'equil",
    category: 'cosmetic',
    score: 88,
    safetyScore: 88,
    ratingTier: 'excellent',
    mrp: '₹645.00',
    netQuantity: '50g',
    highlightReason:
      'Paraben-free & oxybenzone-free broad-spectrum UVA/UVB protection.',
    imageUrl:
      'https://images.unsplash.com/photo-1556228578-0d85b1a4d571?auto=format&fit=crop&w=400&q=80',
  },

  // 11. lip_care
  {
    id: 'alt-jc-lip-01',
    canonicalCategory: 'lip_care',
    name: 'Blood Orange & Rosehip Organic Lip Balm',
    brand: 'Juicy Chemistry',
    category: 'cosmetic',
    score: 94,
    safetyScore: 94,
    ratingTier: 'excellent',
    mrp: '₹350.00',
    netQuantity: '5g',
    highlightReason:
      'Certified organic plant butters & rosehip oil; 0% petroleum jelly, 0% parabens, and 0% synthetic dyes.',
    imageUrl:
      'https://images.unsplash.com/photo-1596462502278-27bfdc403348?auto=format&fit=crop&w=400&q=80',
  },
  {
    id: 'alt-sebamed-lip-02',
    canonicalCategory: 'lip_care',
    name: 'Lip Defense Triple Protection SPF 30 Balm',
    brand: 'Sebamed',
    category: 'cosmetic',
    score: 90,
    safetyScore: 90,
    ratingTier: 'excellent',
    mrp: '₹420.00',
    netQuantity: '4.8g',
    highlightReason:
      'Paraben-free jojoba & vitamin E formula protecting sensitive lips without mineral-oil occlusives.',
    imageUrl:
      'https://images.unsplash.com/photo-1586495777744-4413f21062fa?auto=format&fit=crop&w=400&q=80',
  },

  // Curated Indian Pantry Staples
  {
    id: 'alt-cd-milk-01',
    canonicalCategory: 'dairy_milk',
    name: 'Pure Desi Cow Milk',
    brand: 'Country Delight',
    category: 'food',
    score: 96,
    safetyScore: 96,
    ratingTier: 'excellent',
    mrp: '₹42.00',
    netQuantity: '500ml',
    highlightReason:
      'Farm-to-doorstep chilled cow milk with A2 protein profile, zero reconstituted milk powder, and zero preservatives.',
    imageUrl:
      'https://images.unsplash.com/photo-1527153857715-3908f2ae5e81?auto=format&fit=crop&w=400&q=80',
  },
  {
    id: 'alt-ak-milk-02',
    canonicalCategory: 'dairy_milk',
    name: 'Organic Whole Cow Milk',
    brand: 'Akshayakalpa Organic',
    category: 'food',
    score: 98,
    safetyScore: 98,
    ratingTier: 'excellent',
    mrp: '₹48.00',
    netQuantity: '500ml',
    highlightReason:
      'Certified organic dairy from pasture-grazed cattle with 0 antibiotic residues and 0 synthetic hormones.',
    imageUrl:
      'https://images.unsplash.com/photo-1563636619-e9143da7973b?auto=format&fit=crop&w=400&q=80',
  },
  {
    id: 'alt-aash-salt-01',
    canonicalCategory: 'salt',
    name: 'Himalayan Pink Rock Salt',
    brand: 'Aashirvaad',
    category: 'food',
    score: 92,
    safetyScore: 92,
    ratingTier: 'excellent',
    mrp: '₹95.00',
    netQuantity: '1 kg',
    highlightReason:
      'Naturally mined rock salt crystals with zero synthetic anti-caking ferrocyanide additives.',
    imageUrl:
      'https://images.unsplash.com/photo-1626200419199-391ae4be7a41?auto=format&fit=crop&w=400&q=80',
  },
  {
    id: 'alt-tata-lite-02',
    canonicalCategory: 'salt',
    name: 'Tata Salt SuperLite (30% Less Sodium)',
    brand: 'Tata Salt',
    category: 'food',
    score: 94,
    safetyScore: 94,
    ratingTier: 'excellent',
    mrp: '₹60.00',
    netQuantity: '1 kg',
    highlightReason:
      '30% lower sodium chloride balanced with potassium salt for blood pressure management.',
    imageUrl:
      'https://images.unsplash.com/photo-1518110925495-5fe2fda0442c?auto=format&fit=crop&w=400&q=80',
  },
  {
    id: 'alt-yb-cereal-01',
    canonicalCategory: 'breakfast_cereal',
    name: '100% Rolled Wholegrain Oats',
    brand: 'Yoga Bar',
    category: 'food',
    score: 95,
    safetyScore: 95,
    ratingTier: 'excellent',
    mrp: '₹249.00',
    netQuantity: '1 kg',
    highlightReason:
      'Single-ingredient complex beta-glucan fibre with 0 added sugar and 0 malt extract.',
    imageUrl:
      'https://images.unsplash.com/photo-1517673400267-0251440c45dc?auto=format&fit=crop&w=400&q=80',
  },
];
