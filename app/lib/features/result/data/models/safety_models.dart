import 'product.dart';

class CosmeticSafetyScore {
  const CosmeticSafetyScore(this.value) : assert(value >= 0 && value <= 100);

  final int value;

  SafetyClassification get classification {
    if (value >= 80) return SafetyClassification.safe;
    if (value >= 60) return SafetyClassification.needsAttention;
    if (value >= 1) return SafetyClassification.flagged;
    return SafetyClassification.unknown;
  }
}

class Ingredient {
  const Ingredient({
    required this.name,
    required this.classification,
    required this.purpose,
    required this.concerns,
    required this.warnings,
    required this.verificationStatus,
  });

  final String name;
  final SafetyClassification classification;
  final String purpose;
  final List<String> concerns;
  final List<String> warnings;
  final VerificationStatus verificationStatus;

  factory Ingredient.fromJson(Map<String, dynamic> json) => Ingredient(
    name: json['name']?.toString() ?? '',
    classification: _classificationFromJson(json['classification']),
    purpose: json['purpose']?.toString() ?? 'Ingredient',
    concerns: _stringList(json['concerns']),
    warnings: _stringList(json['warnings']),
    verificationStatus: _verificationFromJson(json['verification_status']),
  );

  Map<String, dynamic> toJson() => <String, dynamic>{
    'name': name,
    'classification': classification.name,
    'purpose': purpose,
    'concerns': concerns,
    'warnings': warnings,
    'verification_status': verificationStatus.name,
  };
}

enum LegalFieldStatus { compliant, nonCompliant, missing, unableToVerify }

class FlaggedIngredient {
  const FlaggedIngredient({
    required this.name,
    required this.hazardLevel,
    required this.reason,
    this.category,
    this.scientificDetails,
    this.regulatoryStatus,
    this.eNumber,
    this.dataSource,
    this.isVerified,
  });

  final String name;
  final String hazardLevel;
  final String reason;
  final String? category;
  final String? scientificDetails;
  final String? regulatoryStatus;
  final String? eNumber;
  final String? dataSource;
  final bool? isVerified;

  factory FlaggedIngredient.fromJson(Map<String, dynamic> json) =>
      FlaggedIngredient(
        name: json['name']?.toString() ?? '',
        hazardLevel: json['hazard_level']?.toString() ?? 'info',
        reason: json['reason']?.toString() ?? '',
        category: json['category']?.toString(),
        scientificDetails: json['scientific_details']?.toString(),
        regulatoryStatus: json['regulatory_status']?.toString(),
        eNumber: json['e_number']?.toString(),
        dataSource: json['data_source']?.toString(),
        isVerified: json['is_verified'] as bool?,
      );

  Map<String, dynamic> toJson() => <String, dynamic>{
    'name': name,
    'hazard_level': hazardLevel,
    'reason': reason,
    'category': category,
    'scientific_details': scientificDetails,
    'regulatory_status': regulatoryStatus,
    'e_number': eNumber,
    'data_source': dataSource,
    'is_verified': isVerified,
  };
}

class LegalMetrologyInfo {
  const LegalMetrologyInfo({
    required this.mrp,
    required this.netQuantity,
    required this.manufacturer,
    required this.expiryDate,
    required this.mandatoryDeclarations,
    required this.fieldStatuses,
    this.compliant,
    this.manufactureDate,
    this.batchNumber,
    this.manufacturerAddress,
    this.consumerCareDetails,
    this.countryOfOrigin,
    this.fssaiLicenseNumber,
    this.missingFields = const <String>[],
    this.complianceScore,
    this.notes,
  });

  final String? mrp;
  final String? netQuantity;
  final String? manufacturer;
  final String? expiryDate;
  final bool? compliant;
  final String? manufactureDate;
  final String? batchNumber;
  final String? manufacturerAddress;
  final String? consumerCareDetails;
  final String? countryOfOrigin;
  final String? fssaiLicenseNumber;
  final List<String> missingFields;
  final double? complianceScore;
  final String? notes;
  final List<String> mandatoryDeclarations;
  final Map<String, LegalFieldStatus> fieldStatuses;

  bool get isCompliant =>
      compliant ??
      (fieldStatuses.isNotEmpty &&
          fieldStatuses.values.every(
            (status) => status == LegalFieldStatus.compliant,
          ));

  factory LegalMetrologyInfo.fromJson(Map<String, dynamic> json) {
    final missing = _stringList(json['missing_fields']);
    final declarations = <String>[
      'MRP',
      'Net quantity',
      'Manufacturer',
      'Expiry date',
      if (json['batch_number'] != null) 'Batch number',
      if (json['fssai_license_number'] != null) 'FSSAI license',
    ];
    final fieldStatuses = <String, LegalFieldStatus>{
      for (final entry in <String, String>{
        'MRP': 'mrp',
        'Net quantity': 'net_quantity',
        'Manufacturer': 'manufacturer_name',
        'Expiry date': 'expiry_date',
        'Batch number': 'batch_number',
        'FSSAI license': 'fssai',
      }.entries)
        if (declarations.contains(entry.key))
          entry.key: missing.contains(entry.value)
              ? LegalFieldStatus.missing
              : json['compliant'] == true
              ? LegalFieldStatus.compliant
              : LegalFieldStatus.unableToVerify,
    };

    return LegalMetrologyInfo(
      compliant: json['compliant'] as bool?,
      mrp: json['mrp']?.toString(),
      netQuantity: json['net_quantity']?.toString(),
      expiryDate: json['expiry_date']?.toString(),
      manufactureDate: json['manufacture_date']?.toString(),
      batchNumber: json['batch_number']?.toString(),
      manufacturer: json['manufacturer_name']?.toString(),
      manufacturerAddress: json['manufacturer_address']?.toString(),
      consumerCareDetails: json['consumer_care_details']?.toString(),
      countryOfOrigin: json['country_of_origin']?.toString(),
      fssaiLicenseNumber: json['fssai_license_number']?.toString(),
      missingFields: missing,
      complianceScore: (json['compliance_score'] as num?)?.toDouble(),
      notes: json['notes']?.toString(),
      mandatoryDeclarations: declarations,
      fieldStatuses: fieldStatuses,
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
    'compliant': isCompliant,
    'mrp': mrp,
    'net_quantity': netQuantity,
    'expiry_date': expiryDate,
    'manufacture_date': manufactureDate,
    'batch_number': batchNumber,
    'manufacturer_name': manufacturer,
    'manufacturer_address': manufacturerAddress,
    'consumer_care_details': consumerCareDetails,
    'country_of_origin': countryOfOrigin,
    'fssai_license_number': fssaiLicenseNumber,
    'missing_fields': missingFields,
    'compliance_score': complianceScore,
    'notes': notes,
  };
}

typedef LegalMetrology = LegalMetrologyInfo;

class ScoreExplanation {
  const ScoreExplanation({
    required this.why,
    required this.verifiedItems,
    required this.uncertainItems,
  });

  final String why;
  final List<String> verifiedItems;
  final List<String> uncertainItems;

  factory ScoreExplanation.fromJson(Map<String, dynamic> json) =>
      ScoreExplanation(
        why: json['why']?.toString() ?? '',
        verifiedItems: _stringList(json['verified_items']),
        uncertainItems: _stringList(json['uncertain_items']),
      );

  Map<String, dynamic> toJson() => <String, dynamic>{
    'why': why,
    'verified_items': verifiedItems,
    'uncertain_items': uncertainItems,
  };
}

SafetyClassification _classificationFromJson(Object? value) =>
    SafetyClassification.values.firstWhere(
      (item) => item.name == value?.toString(),
      orElse: () => SafetyClassification.unknown,
    );

VerificationStatus _verificationFromJson(Object? value) =>
    VerificationStatus.values.firstWhere(
      (item) => item.name == value?.toString(),
      orElse: () => VerificationStatus.uncertain,
    );

List<String> _stringList(Object? value) => value is List
    ? value.map((item) => item.toString()).toList()
    : const <String>[];
