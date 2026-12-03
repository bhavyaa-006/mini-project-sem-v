import '../../../result/data/models/product.dart';

class HistoryItem {
  const HistoryItem({
    required this.id,
    required this.product,
    required this.safetyScore,
    required this.classification,
    required this.scannedAt,
    this.resultId,
  });

  final String id;
  final String? resultId;
  final Product product;
  final int safetyScore;
  final SafetyClassification classification;
  final DateTime scannedAt;

  factory HistoryItem.fromJson(Map<String, dynamic> json) {
    final score = ((json['score'] as num?) ?? 0).round().clamp(0, 100);
    return HistoryItem(
      id: json['id']?.toString() ?? '',
      resultId: json['id']?.toString(),
      product: Product(
        id: json['product_id']?.toString(),
        barcode: '',
        name: json['product_name']?.toString() ?? '',
        brand: json['brand']?.toString() ?? '',
        category: json['category']?.toString().toLowerCase() == 'cosmetic'
            ? ProductCategory.cosmetic
            : ProductCategory.food,
        imageUrl: json['thumbnail_url']?.toString(),
      ),
      safetyScore: score,
      classification: score >= 80
          ? SafetyClassification.safe
          : score >= 60
          ? SafetyClassification.needsAttention
          : score > 0
          ? SafetyClassification.flagged
          : SafetyClassification.unknown,
      scannedAt:
          DateTime.tryParse(json['timestamp']?.toString() ?? '') ??
          DateTime.now(),
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
    'id': id,
    'product_id': product.id,
    'product_name': product.name,
    'brand': product.brand,
    'category': product.category.name,
    'score': safetyScore,
    'rating_tier': _ratingTier(safetyScore),
    'rating_label': _ratingLabel(safetyScore),
    'is_compliant': false,
    'flagged_count': 0,
    'timestamp': scannedAt.toIso8601String(),
    'thumbnail_url': product.imageUrl,
  };
}

String _ratingTier(int score) => score >= 75
    ? 'excellent'
    : score >= 50
    ? 'good'
    : score >= 25
    ? 'mediocre'
    : 'poor';

String _ratingLabel(int score) => switch (_ratingTier(score)) {
  'excellent' => 'Excellent',
  'good' => 'Good',
  'mediocre' => 'Mediocre',
  _ => 'Poor / Risky',
};
