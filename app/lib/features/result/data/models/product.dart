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

  factory Product.fromJson(Map<String, dynamic> json) => Product(
    id: json['id']?.toString(),
    barcode: json['barcode']?.toString() ?? '',
    name: json['name']?.toString() ?? '',
    brand: json['brand']?.toString() ?? '',
    category: _categoryFromJson(json['category']),
    imageUrl: json['image_url']?.toString(),
  );

  Map<String, dynamic> toJson() => <String, dynamic>{
    'id': id,
    'barcode': barcode.isEmpty ? null : barcode,
    'name': name,
    'brand': brand,
    'category': category.name,
    'image_url': imageUrl,
  };
}

ProductCategory _categoryFromJson(Object? value) =>
    switch (value?.toString().toLowerCase()) {
      'food' => ProductCategory.food,
      'cosmetic' || 'cosmetics' => ProductCategory.cosmetic,
      _ => ProductCategory.unknown,
    };
