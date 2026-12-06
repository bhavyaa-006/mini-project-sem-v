import '../../../alternatives/data/models/alternative_product.dart';
import 'product.dart';
import 'safety_models.dart';

class ScanResult {
  const ScanResult({
    required this.id,
    required this.product,
    required this.timestamp,
    required this.overallSafetyScore,
    required this.safetyClassification,
    this.nutriScore,
    this.cosmeticSafetyScore,
    this.ingredients = const <Ingredient>[],
    this.flaggedIngredients = const <FlaggedIngredient>[],
    required this.legalMetrology,
    required this.explanation,
    this.summary = '',
    this.ratingTier,
    this.ratingLabel,
    this.safetyScore,
    this.ingredientsText,
    this.packVerified,
    this.positivePoints = const <String>[],
    this.negativePoints = const <String>[],
    this.nutritionFacts = const <String, double>{},
    this.alternatives = const <AlternativeProduct>[],
    this.source,
    this.sourceUrls = const <String>[],
<<<<<<< HEAD
    this.extractionPath,
    this.extractionNote,
    this.missingPanelsHint = const <String>[],
    this.enrichmentStatus,
    this.enrichmentNote,
    this.isUnverifiedWebData = false,
    this.enrichmentSources = const <String>[],
    this.fieldSources = const <String, String>{},
=======
    this.scoreStatus = 'insufficient_data',
    this.scoreConfidence,
    this.scoreReason,
    this.missingScoreFields = const <String>[],
    this.scoreFactors = const <Map<String, dynamic>>[],
    this.scoreAssumptions = const <String>[],
    this.scoreSource,
    this.resolutionStatus = 'resolved',
    this.candidates = const <SearchCandidate>[],
    this.dataSource,
    this.fieldSources = const <String, String>{},
    this.fieldConfidences = const <String, String>{},
    this.isUnverifiedWebResult = false,
    this.extractionPath,
    this.listedPrice,
    this.listedPriceLabel,
    this.alternativesStatus = 'insufficient_data',
    this.alternativesReason,
    this.productExpired = false,
    this.expiryWarning,
>>>>>>> origin/main
  }) : assert(
         overallSafetyScore == null ||
             (overallSafetyScore >= 0 && overallSafetyScore <= 100),
       );

  final String id;
  final Product product;
  final DateTime timestamp;
  final int? overallSafetyScore;
  final SafetyClassification safetyClassification;
  final NutriScore? nutriScore;
  final CosmeticSafetyScore? cosmeticSafetyScore;
  final List<Ingredient> ingredients;
  final List<FlaggedIngredient> flaggedIngredients;
  final LegalMetrologyInfo legalMetrology;
  final ScoreExplanation explanation;
  final String summary;
  final String? ratingTier;
  final String? ratingLabel;
  final int? safetyScore;
  final String? ingredientsText;
  final bool? packVerified;
  final List<String> positivePoints;
  final List<String> negativePoints;
  final Map<String, double> nutritionFacts;
  final List<AlternativeProduct> alternatives;
  final String? source;
  final List<String> sourceUrls;
<<<<<<< HEAD
  final String? extractionPath;
  final String? extractionNote;
  final List<String> missingPanelsHint;
  final String? enrichmentStatus;
  final String? enrichmentNote;
  final bool isUnverifiedWebData;
  final List<String> enrichmentSources;
  final Map<String, String> fieldSources;
=======
  final String scoreStatus;
  final String? scoreConfidence;
  final String? scoreReason;
  final List<String> missingScoreFields;
  final List<Map<String, dynamic>> scoreFactors;
  final List<String> scoreAssumptions;
  final String? scoreSource;
  final String resolutionStatus;
  final List<SearchCandidate> candidates;
  final String? dataSource;
  final Map<String, String> fieldSources;
  final Map<String, String> fieldConfidences;
  final bool isUnverifiedWebResult;
  final String? extractionPath;
  final String? listedPrice;
  final String? listedPriceLabel;
  final String alternativesStatus;
  final String? alternativesReason;
  final bool productExpired;
  final String? expiryWarning;
>>>>>>> origin/main

  String? get productType => switch (product.category) {
    ProductCategory.food => 'food',
    ProductCategory.cosmetic => 'cosmetics',
    ProductCategory.unknown => null,
  };

  factory ScanResult.fromJson(Map<String, dynamic> json) {
    final productId = json['id']?.toString();
    final rawType = (json['product_type'] ?? json['category'])
        ?.toString()
        .trim()
        .toLowerCase();
    final category = switch (rawType) {
      'food' => ProductCategory.food,
      'cosmetic' || 'cosmetics' => ProductCategory.cosmetic,
      _ => ProductCategory.unknown,
    };
    final rawScore = json['score'];
    final score = rawScore is num && rawScore.isFinite
        ? rawScore.round().clamp(0, 100)
        : null;
    final flags = _mapList(
      json['flagged_ingredients'],
    ).map(FlaggedIngredient.fromJson).toList();
    final backendIngredients = _stringList(json['ingredients_list']);
    final ingredientNames = backendIngredients.isNotEmpty
        ? backendIngredients
        : flags.map((item) => item.name).toList();
    final ingredients = ingredientNames.map((name) {
      final flag = flags.cast<FlaggedIngredient?>().firstWhere(
        (item) => item?.name.toLowerCase() == name.toLowerCase(),
        orElse: () => null,
      );
      final classification = switch (flag?.hazardLevel.toLowerCase()) {
        'high' => SafetyClassification.flagged,
        'moderate' || 'low' => SafetyClassification.needsAttention,
        'info' => SafetyClassification.unknown,
        _ =>
          category == ProductCategory.unknown
              ? SafetyClassification.unknown
              : SafetyClassification.safe,
      };
      return Ingredient(
        name: name,
        classification: classification,
        purpose: flag?.category ?? 'Product ingredient',
        concerns: flag == null ? const <String>[] : <String>[flag.reason],
        warnings: <String>[
          if (flag?.scientificDetails case final details?) details,
          if (flag?.regulatoryStatus case final status?) status,
        ],
        verificationStatus: category == ProductCategory.unknown
            ? VerificationStatus.uncertain
            : VerificationStatus.verified,
      );
    }).toList();
    final nutriScoreValue = json['nutri_score']?.toString().toLowerCase();
    final nutriScore = NutriScore.values.where(
      (item) => item.name == nutriScoreValue,
    );
    final timestamp = DateTime.tryParse(json['scanned_at']?.toString() ?? '');
    final alternatives = _mapList(
      json['alternatives'],
    ).map(AlternativeProduct.fromJson).toList(growable: false);

    final legalMetrology = LegalMetrologyInfo.fromJson(
      _map(json['legal_metrology']),
    );
    final rawPositive = _stringList(json['positive_points']);
    final rawNegative = _stringList(json['negative_points']);
    final verifiedItems = rawPositive.isNotEmpty
        ? rawPositive
        : legalMetrology.verifiedFields.isNotEmpty
        ? <String>[
            'Verified label declarations: ${legalMetrology.verifiedFields.join(', ')}.',
          ]
        : const <String>[];
    final uncertainItems = legalMetrology.missingFields.isEmpty
        ? rawNegative
              .where((item) => !item.startsWith('Missing label fields:'))
              .toList(growable: false)
        : rawNegative;

    return ScanResult(
      id: json['scan_id']?.toString() ?? '',
      product: Product(
        id: json['product_id']?.toString() ?? productId,
        barcode: json['barcode']?.toString() ?? '',
        name:
            (json['name'] ?? json['product_name'] ?? json['product_name_en'])
                ?.toString() ??
            '',
        brand: (json['brand'] ?? json['brands'])?.toString() ?? '',
        category: category,
        imageUrl: (json['image_url'] ?? json['image_front_url'])?.toString(),
      ),
      timestamp: timestamp ?? DateTime.now(),
      overallSafetyScore: score,
      safetyClassification: score == null
          ? SafetyClassification.unknown
          : score >= 80
          ? SafetyClassification.safe
          : score >= 60
          ? SafetyClassification.needsAttention
          : score > 0
          ? SafetyClassification.flagged
          : SafetyClassification.unknown,
      nutriScore: category == ProductCategory.cosmetic || nutriScore.isEmpty
          ? null
          : nutriScore.first,
      cosmeticSafetyScore:
          category == ProductCategory.cosmetic &&
              ((json['safety_score'] as num?) ?? score) != null
          ? CosmeticSafetyScore(
              (((json['safety_score'] as num?) ?? score)!).round().clamp(
                0,
                100,
              ),
            )
          : null,
      ingredients: ingredients,
      flaggedIngredients: flags,
      legalMetrology: legalMetrology,
      explanation: ScoreExplanation(
        why: json['summary']?.toString() ?? '',
        verifiedItems: verifiedItems,
        uncertainItems: uncertainItems,
      ),
      summary: json['summary']?.toString() ?? '',
      ratingTier: json['rating_tier']?.toString(),
      ratingLabel: json['rating_label']?.toString(),
      safetyScore: (json['safety_score'] as num?)?.round(),
      ingredientsText: json['ingredients_text']?.toString(),
      packVerified: json['pack_verified'] as bool?,
      positivePoints: verifiedItems,
      negativePoints: uncertainItems,
      nutritionFacts: category == ProductCategory.cosmetic
          ? const <String, double>{}
          : _numberMap(json['nutrition_facts']),
      alternatives: alternatives,
      source: json['source']?.toString(),
<<<<<<< HEAD
      sourceUrls: _stringList(json['source_urls']),
      extractionPath: json['extraction_path']?.toString(),
      extractionNote: json['extraction_note']?.toString(),
      missingPanelsHint: _stringList(json['missing_panels_hint']),
      enrichmentStatus: json['enrichment_status']?.toString(),
      enrichmentNote: json['enrichment_note']?.toString(),
      isUnverifiedWebData: json['is_unverified_web_data'] == true,
      enrichmentSources: _stringList(json['enrichment_sources']),
      fieldSources: _stringMap(json['field_sources']),
=======
      sourceUrls: _stringList(json['sources'] ?? json['source_urls']),
      scoreStatus:
          json['score_status']?.toString() ??
          (score == null ? 'insufficient_data' : 'ok'),
      scoreConfidence: json['score_confidence']?.toString(),
      scoreReason: json['score_reason']?.toString(),
      missingScoreFields: _stringList(json['missing_score_fields']),
      scoreFactors: _mapList(json['score_factors']),
      scoreAssumptions: _stringList(json['score_assumptions']),
      scoreSource: json['score_source']?.toString(),
      resolutionStatus: json['resolution_status']?.toString() ?? 'resolved',
      candidates: _mapList(
        json['candidates'],
      ).map(SearchCandidate.fromJson).toList(growable: false),
      dataSource: json['data_source']?.toString(),
      fieldSources: _stringMap(json['field_sources']),
      fieldConfidences: _stringMap(json['field_confidences']),
      isUnverifiedWebResult: json['is_unverified_web_result'] == true,
      extractionPath: json['extraction_path']?.toString(),
      listedPrice: json['listed_price']?.toString(),
      listedPriceLabel: json['listed_price_label']?.toString(),
      alternativesStatus:
          json['alternatives_status']?.toString() ?? 'insufficient_data',
      alternativesReason: json['alternatives_reason']?.toString(),
      productExpired: json['product_expired'] == true,
      expiryWarning: json['expiry_warning']?.toString(),
>>>>>>> origin/main
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
    'scan_id': id,
    'id': product.id,
    'barcode': product.barcode.isEmpty ? null : product.barcode,
    'name': product.name,
    'brand': product.brand,
    'category': product.category.name,
    'product_type': productType,
    'score': overallSafetyScore,
    'rating_tier': ratingTier,
    'rating_label': ratingLabel,
    'nutri_score': nutriScore?.name.toUpperCase(),
    'safety_score': safetyScore,
    'summary': summary.isEmpty ? explanation.why : summary,
    'image_url': product.imageUrl,
    'ingredients_text': ingredientsText,
    'ingredients_list': ingredients.map((item) => item.name).toList(),
    'flagged_ingredients': flaggedIngredients
        .map((item) => item.toJson())
        .toList(),
    'positive_points': positivePoints,
    'negative_points': negativePoints,
    'legal_metrology': legalMetrology.toJson(),
    'nutrition_facts': nutritionFacts,
    'alternatives': alternatives.map((item) => item.toJson()).toList(),
    'scanned_at': timestamp.toIso8601String(),
    'pack_verified': packVerified,
    'source': source,
    'source_urls': sourceUrls,
<<<<<<< HEAD
    'extraction_path': extractionPath,
    'extraction_note': extractionNote,
    'missing_panels_hint': missingPanelsHint,
    'enrichment_status': enrichmentStatus,
    'enrichment_note': enrichmentNote,
    'is_unverified_web_data': isUnverifiedWebData,
    'enrichment_sources': enrichmentSources,
    'field_sources': fieldSources,
=======
    'score_status': scoreStatus,
    'score_source': scoreSource,
    'score_confidence': scoreConfidence,
    'score_reason': scoreReason,
    'missing_score_fields': missingScoreFields,
    'score_factors': scoreFactors,
    'score_assumptions': scoreAssumptions,
    'resolution_status': resolutionStatus,
    'candidates': candidates.map((item) => item.toJson()).toList(),
    'data_source': dataSource,
    'sources': sourceUrls,
    'field_sources': fieldSources,
    'field_confidences': fieldConfidences,
    'is_unverified_web_result': isUnverifiedWebResult,
    'extraction_path': extractionPath,
    'listed_price': listedPrice,
    'listed_price_label': listedPriceLabel,
    'alternatives_status': alternativesStatus,
    'alternatives_reason': alternativesReason,
    'product_expired': productExpired,
    'expiry_warning': expiryWarning,
>>>>>>> origin/main
  };

  SafetyClassification get scoreBand {
    if (overallSafetyScore == null) return SafetyClassification.unknown;
    if (overallSafetyScore! >= 80) return SafetyClassification.safe;
    if (overallSafetyScore! >= 60) return SafetyClassification.needsAttention;
    if (overallSafetyScore! > 0) return SafetyClassification.flagged;
    return SafetyClassification.unknown;
  }
}

class SearchCandidate {
  const SearchCandidate({
    required this.name,
    this.brand,
    this.variant,
    this.size,
    this.barcode,
    this.category,
    this.sourceUrl,
    this.dataSource,
  });
  final String name;
  final String? brand, variant, size, barcode, category, sourceUrl, dataSource;
  factory SearchCandidate.fromJson(Map<String, dynamic> json) =>
      SearchCandidate(
        name: json['name']?.toString() ?? '',
        brand: json['brand']?.toString(),
        variant: json['variant']?.toString(),
        size: json['size']?.toString(),
        barcode: json['barcode']?.toString(),
        category: json['category']?.toString(),
        sourceUrl: json['source_url']?.toString(),
        dataSource: json['data_source']?.toString(),
      );
  Map<String, dynamic> toJson() => <String, dynamic>{
    'name': name,
    'brand': brand,
    'variant': variant,
    'size': size,
    'barcode': barcode,
    'category': category,
    'source_url': sourceUrl,
    'data_source': dataSource,
  };
}

Map<String, dynamic> _map(Object? value) => value is Map
    ? value.map((key, entryValue) => MapEntry(key.toString(), entryValue))
    : <String, dynamic>{};

<<<<<<< HEAD
Map<String, String> _stringMap(Object? value) => _map(value).map(
  (key, entryValue) => MapEntry(key, entryValue.toString()),
);
=======
Map<String, String> _stringMap(Object? value) => value is Map
    ? <String, String>{
        for (final entry in value.entries)
          if (entry.value != null) entry.key.toString(): entry.value.toString(),
      }
    : const <String, String>{};
>>>>>>> origin/main

List<Map<String, dynamic>> _mapList(Object? value) => value is List
    ? value
          .whereType<Map>()
          .map(
            (item) => item.map((key, value) => MapEntry(key.toString(), value)),
          )
          .toList()
    : <Map<String, dynamic>>[];

List<String> _stringList(Object? value) => value is List
    ? value.map((item) => item.toString()).toList()
    : const <String>[];

Map<String, double> _numberMap(Object? value) {
  if (value is! Map) return const <String, double>{};
  return <String, double>{
    for (final entry in value.entries)
      if (entry.value is num && (entry.value as num).isFinite)
        entry.key.toString(): (entry.value as num).toDouble(),
  };
}
