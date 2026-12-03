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
  }) : assert(overallSafetyScore >= 0 && overallSafetyScore <= 100);

  final String id;
  final Product product;
  final DateTime timestamp;
  final int overallSafetyScore;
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

  factory ScanResult.fromJson(Map<String, dynamic> json) {
    final productId = json['id']?.toString();
    final category = json['category']?.toString().toLowerCase() == 'cosmetic'
        ? ProductCategory.cosmetic
        : ProductCategory.food;
    final score = ((json['score'] as num?) ?? 0).round().clamp(0, 100);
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
        _ => SafetyClassification.unknown,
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
        verificationStatus: flag?.isVerified == true
            ? VerificationStatus.verified
            : VerificationStatus.uncertain,
      );
    }).toList();
    final nutriScoreValue = json['nutri_score']?.toString().toLowerCase();
    final nutriScore = NutriScore.values.where(
      (item) => item.name == nutriScoreValue,
    );
    final timestamp = DateTime.tryParse(json['scanned_at']?.toString() ?? '');

    return ScanResult(
      id: json['scan_id']?.toString() ?? '',
      product: Product(
        id: productId,
        barcode: json['barcode']?.toString() ?? '',
        name: json['name']?.toString() ?? '',
        brand: json['brand']?.toString() ?? '',
        category: category,
        imageUrl: json['image_url']?.toString(),
      ),
      timestamp: timestamp ?? DateTime.now(),
      overallSafetyScore: score,
      safetyClassification: score >= 80
          ? SafetyClassification.safe
          : score >= 60
          ? SafetyClassification.needsAttention
          : score > 0
          ? SafetyClassification.flagged
          : SafetyClassification.unknown,
      nutriScore: nutriScore.isEmpty ? null : nutriScore.first,
      cosmeticSafetyScore: category == ProductCategory.cosmetic
          ? CosmeticSafetyScore(
              ((json['safety_score'] as num?) ?? score).round().clamp(0, 100),
            )
          : null,
      ingredients: ingredients,
      flaggedIngredients: flags,
      legalMetrology: LegalMetrologyInfo.fromJson(
        _map(json['legal_metrology']),
      ),
      explanation: ScoreExplanation(
        why: json['summary']?.toString() ?? '',
        verifiedItems: _stringList(json['positive_points']),
        uncertainItems: _stringList(json['negative_points']),
      ),
      summary: json['summary']?.toString() ?? '',
      ratingTier: json['rating_tier']?.toString(),
      ratingLabel: json['rating_label']?.toString(),
      safetyScore: (json['safety_score'] as num?)?.round(),
      ingredientsText: json['ingredients_text']?.toString(),
      packVerified: json['pack_verified'] as bool?,
      positivePoints: _stringList(json['positive_points']),
      negativePoints: _stringList(json['negative_points']),
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
    'scan_id': id,
    'id': product.id,
    'barcode': product.barcode.isEmpty ? null : product.barcode,
    'name': product.name,
    'brand': product.brand,
    'category': product.category.name,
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
    'alternatives': const <Map<String, dynamic>>[],
    'scanned_at': timestamp.toIso8601String(),
    'pack_verified': packVerified,
  };

  SafetyClassification get scoreBand {
    if (overallSafetyScore >= 80) return SafetyClassification.safe;
    if (overallSafetyScore >= 60) return SafetyClassification.needsAttention;
    if (overallSafetyScore > 0) return SafetyClassification.flagged;
    return SafetyClassification.unknown;
  }
}

Map<String, dynamic> _map(Object? value) =>
    value is Map<String, dynamic> ? value : <String, dynamic>{};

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
