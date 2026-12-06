import '../../../result/data/models/product.dart';

class AlternativeProduct {
  const AlternativeProduct({
    required this.product,
    required this.safetyScore,
    required this.reason,
    this.mrp,
    this.netQuantity,
    this.whyBetter = const <String>[],
    this.tradeOffs = const <String>[],
    this.unverifiedFields = const <String>[],
    this.pricePerUnit,
    this.priceUnit,
    this.complianceStatus,
    this.subCategory,
    this.dataSource,
  });

  final Product product;
  final int? safetyScore;
  final String reason;
  final String? mrp;
  final String? netQuantity;
  final List<String> whyBetter, tradeOffs, unverifiedFields;
  final double? pricePerUnit;
  final String? priceUnit, complianceStatus, subCategory, dataSource;

  String get selectionKey {
    final id = product.id;
    if (id != null && id.isNotEmpty) return id;
    if (product.barcode.isNotEmpty) return product.barcode;
    return '${product.name}::${product.brand}';
  }

  factory AlternativeProduct.fromJson(Map<String, dynamic> json) {
    final nestedProduct = asJsonMap(json['product']);
    final nested = <Map<String, dynamic>>[nestedProduct];
    return AlternativeProduct(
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
        category: parseProductCategoryFromJson(
          json,
          nestedMaps: nested,
          fallback: ProductCategory.food,
        ),
        imageUrl: pickJsonText(
          json,
          const <String>['image_url', 'image_front_url'],
          nestedMaps: nested,
        ),
      ),
      safetyScore: (json['score'] as num?)?.round().clamp(0, 100),
      reason: json['highlight_reason']?.toString() ?? '',
      mrp: json['mrp']?.toString(),
      netQuantity: json['net_quantity']?.toString(),
      whyBetter: json['why_better'] is List
          ? (json['why_better'] as List).map((e) => e.toString()).toList()
          : const <String>[],
      tradeOffs: json['trade_offs'] is List
          ? (json['trade_offs'] as List).map((e) => e.toString()).toList()
          : const <String>[],
      unverifiedFields: json['unverified_fields'] is List
          ? (json['unverified_fields'] as List)
                .map((e) => e.toString())
                .toList()
          : const <String>[],
      pricePerUnit: (json['price_per_unit'] as num?)?.toDouble(),
      priceUnit: json['price_unit']?.toString(),
      complianceStatus: json['compliance_status']?.toString(),
      subCategory: json['sub_category']?.toString(),
      dataSource: json['data_source']?.toString(),
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
    'id': product.id,
    'name': product.name,
    'brand': product.brand,
    'category': product.category.name,
    'score': safetyScore,
    'rating_tier': safetyScore == null ? null : _ratingTier(safetyScore!),
    'highlight_reason': reason,
    'mrp': mrp,
    'net_quantity': netQuantity,
    'image_url': product.imageUrl,
    'why_better': whyBetter,
    'trade_offs': tradeOffs,
    'unverified_fields': unverifiedFields,
    'price_per_unit': pricePerUnit,
    'price_unit': priceUnit,
    'compliance_status': complianceStatus,
    'sub_category': subCategory,
    'data_source': dataSource,
  };
}

String _ratingTier(int score) => score >= 75
    ? 'excellent'
    : score >= 50
    ? 'good'
    : score >= 25
    ? 'mediocre'
    : 'poor';
