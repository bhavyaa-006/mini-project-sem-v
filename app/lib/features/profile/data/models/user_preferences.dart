enum SkinType { normal, dry, oily, combination, sensitive, unknown }

class UserProfile {
  const UserProfile({
    required this.name,
    required this.email,
    required this.allergies,
    required this.dietaryPreferences,
    required this.skinType,
    required this.ingredientPreferences,
    this.id,
    this.role = 'user',
    this.scansCount = 0,
    this.createdAt,
  });

  final String? id;
  final String name;
  final String email;
  final String role;
  final List<String> allergies;
  final List<String> dietaryPreferences;
  final SkinType skinType;
  final List<String> ingredientPreferences;
  final int scansCount;
  final DateTime? createdAt;

  factory UserProfile.fromJson(Map<String, dynamic> json) => UserProfile(
    id: json['id']?.toString(),
    name: (json['full_name'] ?? json['name'])?.toString() ?? '',
    email: json['email']?.toString() ?? '',
    role: json['role']?.toString() ?? 'user',
    skinType: _skinTypeFromJson(json['skin_type']),
    dietaryPreferences: _stringList(json['dietary_preferences']),
    allergies: _stringList(json['allergies']),
    ingredientPreferences: _stringList(json['ingredient_preferences']),
    scansCount: (json['scans_count'] as num?)?.toInt() ?? 0,
    createdAt: DateTime.tryParse(json['created_at']?.toString() ?? ''),
  );

  Map<String, dynamic> toJson() => <String, dynamic>{
    'id': id,
    'name': name,
    'email': email,
    'role': role,
    'skin_type': skinType.name,
    'dietary_preferences': dietaryPreferences,
    'allergies': allergies,
    'ingredient_preferences': ingredientPreferences,
    'scans_count': scansCount,
    'created_at': createdAt?.toIso8601String(),
  };

  UserProfile copyWith({
    String? name,
    String? email,
    List<String>? allergies,
    List<String>? dietaryPreferences,
    SkinType? skinType,
    List<String>? ingredientPreferences,
  }) {
    return UserProfile(
      id: id,
      name: name ?? this.name,
      email: email ?? this.email,
      role: role,
      allergies: allergies ?? this.allergies,
      dietaryPreferences: dietaryPreferences ?? this.dietaryPreferences,
      skinType: skinType ?? this.skinType,
      ingredientPreferences:
          ingredientPreferences ?? this.ingredientPreferences,
      scansCount: scansCount,
      createdAt: createdAt,
    );
  }
}

SkinType _skinTypeFromJson(Object? value) {
  final normalized = value?.toString().toLowerCase();
  return SkinType.values.firstWhere(
    (type) => type.name == normalized,
    orElse: () => SkinType.unknown,
  );
}

List<String> _stringList(Object? value) => value is List
    ? value.map((item) => item.toString()).toList()
    : const <String>[];
