enum ProductCategory { food, cosmetic, unknown }

enum NutriScore { a, b, c, d, e }

enum SafetyClassification { safe, needsAttention, flagged, unknown }

enum VerificationStatus { verified, uncertain, missing, unableToVerify }

class Product {
  const Product({
    required this.barcode,
    required this.name,
    required this.brand,
    required this.category,
    this.imageUrl,
    this.id,
  });

  final String? id;
  final String barcode;
  final String name;
  final String brand;
  final ProductCategory category;
  final String? imageUrl;

  bool get isFood => category == ProductCategory.food;

  factory Product.fromJson(Map<String, dynamic> json) {
    final nestedProduct = asJsonMap(json['product']);
    final nested = <Map<String, dynamic>>[nestedProduct];
    return Product(
      id: pickJsonText(json, const <String>['product_id', 'id'], nestedMaps: nested),
      barcode: pickJsonText(json, const <String>['barcode'], nestedMaps: nested) ?? '',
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
        const <String>['image_url', 'image_front_url', 'thumbnail_url'],
        nestedMaps: nested,
      ),
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
    'id': id,
    'barcode': barcode.isEmpty ? null : barcode,
    'name': name,
    'product_name': name,
    'brand': brand,
    'category': category.name,
    'product_type': switch (category) {
      ProductCategory.food => 'food',
      ProductCategory.cosmetic => 'cosmetics',
      ProductCategory.unknown => null,
    },
    'image_url': imageUrl,
  };
}

const Set<String> _emptyIdentitySentinels = <String>{
  '',
  'unknown',
  'unknown product',
  'unidentified',
  'unidentified label',
  'not identified',
  'null',
  'none',
};

String? cleanJsonText(Object? value) {
  if (value is Map) {
    return cleanJsonText(value['value']);
  }
  if (value == null) return null;
  final text = value.toString().trim();
  if (_emptyIdentitySentinels.contains(text.toLowerCase())) {
    return null;
  }
  return text;
}

Map<String, dynamic> asJsonMap(Object? value) => value is Map
    ? value.map((key, entryValue) => MapEntry(key.toString(), entryValue))
    : <String, dynamic>{};

String? pickJsonText(
  Map<String, dynamic> json,
  List<String> keys, {
  List<Map<String, dynamic>> nestedMaps = const <Map<String, dynamic>>[],
}) {
  for (final key in keys) {
    final direct = cleanJsonText(json[key]);
    if (direct != null) return direct;
  }
  for (final nested in nestedMaps) {
    for (final key in keys) {
      final value = cleanJsonText(nested[key]);
      if (value != null) return value;
    }
  }
  return null;
}

ProductCategory parseProductCategoryFromJson(
  Map<String, dynamic> json, {
  List<Map<String, dynamic>> nestedMaps = const <Map<String, dynamic>>[],
  ProductCategory fallback = ProductCategory.unknown,
}) {
  final rawType = pickJsonText(
    json,
    const <String>['product_type', 'category'],
    nestedMaps: nestedMaps,
  );
  if (rawType == null) return fallback;
  return switch (rawType.toLowerCase()) {
    'food' => ProductCategory.food,
    'cosmetic' || 'cosmetics' => ProductCategory.cosmetic,
    _ => fallback,
  };
}
