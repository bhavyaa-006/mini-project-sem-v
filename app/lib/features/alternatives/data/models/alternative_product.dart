import '../../../result/data/models/product.dart';

class AlternativeProduct {
  const AlternativeProduct({
    required this.product,
    required this.safetyScore,
    required this.reason,
    this.mrp,
    this.netQuantity,
  });

  final Product product;
  final int safetyScore;
  final String reason;
  final String? mrp;
  final String? netQuantity;

  String get selectionKey {
    final id = product.id;
    if (id != null && id.isNotEmpty) return id;
    if (product.barcode.isNotEmpty) return product.barcode;
    return '${product.name}::${product.brand}';
  }

  factory AlternativeProduct.fromJson(Map<String, dynamic> json) {
    final rawCategory = json['category']?.toString().toLowerCase();
    return AlternativeProduct(
      product: Product(
        id: json['id']?.toString(),
        barcode: json['barcode']?.toString() ?? '',
        name: json['name']?.toString() ?? '',
        brand: json['brand']?.toString() ?? '',
        category: (rawCategory == 'cosmetic' || rawCategory == 'cosmetics')
            ? ProductCategory.cosmetic
            : ProductCategory.food,
        imageUrl: json['image_url']?.toString(),
      ),
      safetyScore: ((json['score'] as num?) ?? 0).round().clamp(0, 100),
      reason: json['highlight_reason']?.toString() ?? '',
      mrp: json['mrp']?.toString(),
      netQuantity: json['net_quantity']?.toString(),
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
    'id': product.id,
    'name': product.name,
    'brand': product.brand,
    'category': product.category.name,
    'score': safetyScore,
    'rating_tier': _ratingTier(safetyScore),
    'highlight_reason': reason,
    'mrp': mrp,
    'net_quantity': netQuantity,
    'image_url': product.imageUrl,
  };
}

String _ratingTier(int score) => score >= 75
    ? 'excellent'
    : score >= 50
    ? 'good'
    : score >= 25
    ? 'mediocre'
    : 'poor';
