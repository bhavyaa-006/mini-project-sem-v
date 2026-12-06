import '../../../result/data/models/product.dart';

class HistoryItem {
  const HistoryItem({
    required this.id,
    required this.product,
    required this.safetyScore,
    required this.classification,
    required this.scannedAt,
    this.resultId,
    this.scoreStatus = 'insufficient_data',
    this.complianceStatus = 'insufficient_data',
  });

  final String id;
  final String? resultId;
  final Product product;
  final int? safetyScore;
  final SafetyClassification classification;
  final DateTime scannedAt;
  final String scoreStatus;
  final String complianceStatus;

  factory HistoryItem.fromJson(Map<String, dynamic> json) {
    final nestedProduct = asJsonMap(json['product']);
    final nested = <Map<String, dynamic>>[nestedProduct];
    final rawScore = json['score'];
    final score = rawScore is num && rawScore.isFinite
        ? rawScore.round().clamp(0, 100)
        : null;
    return HistoryItem(
      id: json['id']?.toString() ?? '',
      resultId: json['id']?.toString(),
      product: Product(
        id: pickJsonText(json, const <String>['product_id', 'id'], nestedMaps: nested),
        barcode:
            pickJsonText(json, const <String>['barcode'], nestedMaps: nested) ??
            '',
        name:
            pickJsonText(
              json,
              const <String>['product_name', 'name', 'product_name_en'],
              nestedMaps: nested,
            ) ??
            '',
        brand:
            pickJsonText(json, const <String>['brand', 'brands'], nestedMaps: nested) ??
            '',
        category: parseProductCategoryFromJson(json, nestedMaps: nested),
        imageUrl: pickJsonText(
          json,
          const <String>['thumbnail_url', 'image_url', 'image_front_url'],
          nestedMaps: nested,
        ),
      ),
      safetyScore: score,
      scoreStatus:
          json['score_status']?.toString() ??
          (score == null ? 'insufficient_data' : 'ok'),
      complianceStatus:
          json['compliance_status']?.toString() ??
          (json['is_compliant'] == true ? 'compliant' : 'insufficient_data'),
      classification: score == null
          ? SafetyClassification.unknown
          : score >= 80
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
    'is_compliant': complianceStatus == 'compliant',
    'score_status': scoreStatus,
    'compliance_status': complianceStatus,
    'flagged_count': 0,
    'timestamp': scannedAt.toIso8601String(),
    'thumbnail_url': product.imageUrl,
  };
}

String? _ratingTier(int? score) => score == null
    ? null
    : score >= 75
    ? 'excellent'
    : score >= 50
    ? 'good'
    : score >= 25
    ? 'mediocre'
    : 'poor';

String? _ratingLabel(int? score) => switch (_ratingTier(score)) {
  'excellent' => 'Excellent',
  'good' => 'Good',
  'mediocre' => 'Mediocre',
  'poor' => 'Poor / Risky',
  _ => null,
};
