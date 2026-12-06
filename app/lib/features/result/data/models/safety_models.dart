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

enum LegalMetrologyOverallStatus { compliant, nonCompliant, insufficientData }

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
    this.verifiedFields = const <String>[],
    this.checks = const <LegalMetrologyCheck>[],
    this.rawOcrText,
    this.overallStatus,
    this.missingRequiredFields = const <String>[],
    this.failedFields = const <String>[],
    this.fieldConfidences = const <String, String>{},
    this.fieldSources = const <String, String>{},
    this.isiBisNumber,
    this.cdscoLicenseNumber,
    this.vegNonVegMark,
    this.productExpired = false,
    this.expiryWarning,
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
  final List<String> verifiedFields;
  final List<LegalMetrologyCheck> checks;
  final String? rawOcrText;
  final List<String> mandatoryDeclarations;
  final Map<String, LegalFieldStatus> fieldStatuses;
  final LegalMetrologyOverallStatus? overallStatus;
  final List<String> missingRequiredFields;
  final List<String> failedFields;
  final Map<String, String> fieldConfidences;
  final Map<String, String> fieldSources;
  final String? isiBisNumber;
  final String? cdscoLicenseNumber;
  final String? vegNonVegMark;
  final bool productExpired;
  final String? expiryWarning;

  LegalMetrologyOverallStatus get status =>
      overallStatus ??
      (compliant == true
          ? LegalMetrologyOverallStatus.compliant
          : compliant == false &&
                fieldStatuses.values.any(
                  (s) => s == LegalFieldStatus.nonCompliant,
                )
          ? LegalMetrologyOverallStatus.nonCompliant
          : LegalMetrologyOverallStatus.insufficientData);
  bool get isCompliant => status == LegalMetrologyOverallStatus.compliant;

  factory LegalMetrologyInfo.fromJson(Map<String, dynamic> json) {
    final missing = _stringList(json['missing_fields']);
    final declarations = <String>[
      ..._stringList(json['mandatory_declarations']),
    ];
    if (declarations.isEmpty) {
      declarations.addAll(<String>[
        'MRP',
        'Net quantity',
        'Manufacturer',
        'Expiry date',
        if (json['batch_number'] != null) 'Batch number',
        if (json['fssai_license_number'] != null) 'FSSAI license',
      ]);
    }
    final verifiedFields = _stringList(
      json['verified_fields'] ?? json['verified_declarations'],
    ).map((field) => _legalFieldLabel(field) ?? field).toList(growable: false);
    final rawStatuses = json['field_statuses'];
    final fieldStatuses = <String, LegalFieldStatus>{};
    if (rawStatuses is Map) {
      for (final entry in rawStatuses.entries) {
        final label = _legalFieldLabel(entry.key.toString());
        if (label != null) fieldStatuses[label] = _legalStatus(entry.value);
      }
    }
    if (fieldStatuses.isEmpty) {
      for (final entry in <String, String>{
        'MRP': 'mrp',
        'Net quantity': 'net_quantity',
        'Manufacturer': 'manufacturer_name',
        'Expiry date': 'expiry_date',
        'Batch number': 'batch_number',
        'FSSAI license': 'fssai_license_number',
      }.entries)
        if (declarations.contains(entry.key))
          fieldStatuses[entry.key] = missing.contains(entry.value)
              ? LegalFieldStatus.missing
              : verifiedFields.contains(entry.key) ||
                    verifiedFields.contains(entry.value)
              ? LegalFieldStatus.compliant
              : LegalFieldStatus.unableToVerify;
    }
    final primaryChecks = _mapList(json['checks']);
    final resolvedChecks = primaryChecks.isNotEmpty
        ? primaryChecks
        : _mapList(json['clause_checks']);

    return LegalMetrologyInfo(
      compliant: json['compliant'] as bool?,
      overallStatus: switch (json['overall_status']?.toString()) {
        'compliant' => LegalMetrologyOverallStatus.compliant,
        'non_compliant' => LegalMetrologyOverallStatus.nonCompliant,
        _ =>
          json.containsKey('overall_status')
              ? LegalMetrologyOverallStatus.insufficientData
              : null,
      },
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
      verifiedFields: verifiedFields,
      checks: resolvedChecks
          .map(LegalMetrologyCheck.fromJson)
          .toList(growable: false),
      rawOcrText: json['raw_ocr_text']?.toString(),
      missingRequiredFields: _stringList(json['missing_required_fields']),
      failedFields: _stringList(json['failed_fields']),
      fieldConfidences: _stringMap(json['field_confidences']),
      fieldSources: _stringMap(json['field_sources']),
      isiBisNumber: json['isi_bis_number']?.toString(),
      cdscoLicenseNumber: json['cdsco_license_number']?.toString(),
      vegNonVegMark: json['veg_non_veg_mark']?.toString(),
      productExpired: json['product_expired'] == true,
      expiryWarning: json['expiry_warning']?.toString(),
      mandatoryDeclarations: declarations,
      fieldStatuses: fieldStatuses,
    );
  }

  Map<String, dynamic> toJson() => <String, dynamic>{
    'compliant': isCompliant,
    'overall_status': status.name == 'nonCompliant'
        ? 'non_compliant'
        : status.name == 'insufficientData'
        ? 'insufficient_data'
        : 'compliant',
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
    'verified_fields': verifiedFields,
    'verified_declarations': verifiedFields,
    'checks': checks.map((item) => item.toJson()).toList(),
    'clause_checks': checks.map((item) => item.toJson()).toList(),
    'raw_ocr_text': rawOcrText,
    'mandatory_declarations': mandatoryDeclarations,
    'field_statuses': <String, String>{
      for (final entry in fieldStatuses.entries) entry.key: entry.value.name,
    },
    'missing_required_fields': missingRequiredFields,
    'failed_fields': failedFields,
    'field_confidences': fieldConfidences,
    'field_sources': fieldSources,
    'isi_bis_number': isiBisNumber,
    'cdsco_license_number': cdscoLicenseNumber,
    'veg_non_veg_mark': vegNonVegMark,
    'product_expired': productExpired,
    'expiry_warning': expiryWarning,
  };
}

class LegalMetrologyCheck {
  const LegalMetrologyCheck({
    required this.clauseId,
    required this.title,
    required this.status,
    this.field,
    this.extractedValue,
    this.note,
    this.source,
    this.checkStatus,
    this.reason,
    this.confidence,
  });

  final String clauseId;
  final String title;
  final String status;
  final String? field;
  final String? extractedValue;
  final String? note;
  final String? source;
  final String? checkStatus;
  final String? reason;
  final String? confidence;

  factory LegalMetrologyCheck.fromJson(Map<String, dynamic> json) =>
      LegalMetrologyCheck(
        clauseId: json['clause_id']?.toString() ?? '',
        title: json['title']?.toString() ?? '',
        status: json['status']?.toString() ?? 'unknown',
        field: json['field']?.toString(),
        extractedValue: json['extracted_value']?.toString(),
        note: json['note']?.toString(),
        source: json['source']?.toString(),
        checkStatus: json['check_status']?.toString(),
        reason: json['reason']?.toString(),
        confidence: json['confidence']?.toString(),
      );

  Map<String, dynamic> toJson() => <String, dynamic>{
    'clause_id': clauseId,
    'title': title,
    'status': status,
    'field': field,
    'extracted_value': extractedValue,
    'note': note,
    'source': source,
    'check_status': checkStatus,
    'reason': reason,
    'confidence': confidence,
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

Map<String, String> _stringMap(Object? value) => value is Map
    ? <String, String>{
        for (final entry in value.entries)
          if (entry.value != null) entry.key.toString(): entry.value.toString(),
      }
    : const <String, String>{};

List<Map<String, dynamic>> _mapList(Object? value) => value is List
    ? value
          .whereType<Map>()
          .map(
            (item) => item.map((key, value) => MapEntry(key.toString(), value)),
          )
          .toList()
    : <Map<String, dynamic>>[];

LegalFieldStatus _legalStatus(Object? value) {
  final status = value?.toString().toLowerCase().replaceAll('_', '');
  return switch (status) {
    'pass' || 'compliant' || 'verified' => LegalFieldStatus.compliant,
    'fail' || 'noncompliant' => LegalFieldStatus.nonCompliant,
    'missing' => LegalFieldStatus.missing,
    _ => LegalFieldStatus.unableToVerify,
  };
}

String? _legalFieldLabel(String field) {
  final normalized = field.toLowerCase().replaceAll(RegExp(r'[^a-z]'), '');
  return switch (normalized) {
    'mrp' || 'maximumretailprice' => 'MRP',
    'netquantity' || 'quantity' => 'Net quantity',
    'manufacturer' || 'manufacturername' => 'Manufacturer',
    'expirydate' || 'bestbefore' => 'Expiry date',
    'manufacturedate' || 'manufacturingdate' => 'Manufacture date',
    'batchnumber' || 'batchno' => 'Batch number',
    'manufactureraddress' || 'address' => 'Manufacturer address',
    'consumercaredetails' || 'consumercare' => 'Consumer care',
    'countryoforigin' || 'origin' => 'Country of origin',
    'fssailicensenumber' || 'fssailicense' => 'FSSAI license',
    _ => null,
  };
}
