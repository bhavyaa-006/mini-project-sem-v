import 'package:material_ui/material_ui.dart';

import '../../../../core/theme/app_colors.dart';
import '../../../../core/theme/app_radius.dart';
import '../../../../core/theme/app_spacing.dart';
import '../../../../core/theme/app_typography.dart';
import '../../../../shared/widgets/app_card.dart';
import '../../../../shared/widgets/primary_button.dart';
import '../../../../shared/widgets/status_badge.dart';
import '../../data/models/product.dart';
import '../../data/models/safety_models.dart';

class LegalMetrologyCard extends StatelessWidget {
  const LegalMetrologyCard({
    required this.legal,
    this.category,
    this.barcodeOnly = false,
    this.onUpload,
    this.isUploading = false,
    this.onConfirmField,
    this.isConfirmingField = false,
    super.key,
  });

  final LegalMetrologyInfo legal;
  final ProductCategory? category;
  final bool barcodeOnly;
  final VoidCallback? onUpload;
  final bool isUploading;
  final Future<bool> Function(String field, String value)? onConfirmField;
  final bool isConfirmingField;

  static AppStatus _badge(LegalFieldStatus status) {
    switch (status) {
      case LegalFieldStatus.compliant:
        return AppStatus.compliant;
      case LegalFieldStatus.nonCompliant:
        return AppStatus.nonCompliant;
      case LegalFieldStatus.missing:
        return AppStatus.informationMissing;
      case LegalFieldStatus.unableToVerify:
        return AppStatus.unableToVerify;
    }
  }

  Future<void> _confirmValue(
    BuildContext context,
    String field,
    String label,
    String? currentValue,
  ) async {
    var enteredValue = currentValue ?? '';
    final confirmedValue = await showDialog<String>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text('Confirm $label'),
        content: TextFormField(
          autofocus: true,
          initialValue: enteredValue,
          onChanged: (value) => enteredValue = value,
          decoration: InputDecoration(
            labelText: 'Printed value',
            hintText: 'Enter the value visible on the package',
          ),
          textCapitalization: TextCapitalization.sentences,
        ),
        actions: <Widget>[
          TextButton(
            onPressed: () => Navigator.pop(dialogContext),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(dialogContext, enteredValue.trim()),
            child: const Text('Confirm'),
          ),
        ],
      ),
    );
    if (confirmedValue == null || confirmedValue.trim().isEmpty) return;
    await onConfirmField?.call(field, confirmedValue.trim());
  }

  @override
  Widget build(BuildContext context) {
    final isCosmetic = category == ProductCategory.cosmetic;
    final values = <String, (String, String?)>{
      'MRP': ('mrp', legal.mrp),
      'Net quantity': ('net_quantity', legal.netQuantity),
      if (isCosmetic)
        'Manufacturer / Importer': ('manufacturer_name', legal.manufacturer)
      else
        'Manufacturer': ('manufacturer_name', legal.manufacturer),
      'Expiry date': ('expiry_date', legal.expiryDate),
      'Manufacture date': ('manufacture_date', legal.manufactureDate),
      'Batch number': ('batch_number', legal.batchNumber),
      'Manufacturer address': (
        'manufacturer_address',
        legal.manufacturerAddress,
      ),
      'Consumer care': ('consumer_care_details', legal.consumerCareDetails),
      'Country of origin': ('country_of_origin', legal.countryOfOrigin),
      if (!isCosmetic)
        'FSSAI license': ('fssai_license_number', legal.fssaiLicenseNumber),
    };

    final overall = switch (legal.status) {
      LegalMetrologyOverallStatus.compliant => AppStatus.compliant,
      LegalMetrologyOverallStatus.nonCompliant => AppStatus.nonCompliant,
      LegalMetrologyOverallStatus.insufficientData =>
        AppStatus.needsVerification,
    };

    final sectionTitle = switch (category) {
      ProductCategory.cosmetic => 'CDSCO & Legal Metrology',
      ProductCategory.food => 'FSSAI & Legal Metrology',
      _ => 'Legal Metrology',
    };

    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Row(
            children: <Widget>[
              Expanded(child: Text(sectionTitle, style: AppTypography.title)),
              StatusBadge(status: overall),
            ],
          ),
          const SizedBox(height: AppSpacing.md),
          if (legal.status == LegalMetrologyOverallStatus.insufficientData)
            const Text(
              'Needs Verification — pack declarations require a clear photo of the product label.',
              style: TextStyle(color: AppColors.warning),
            ),
          if (legal.productExpired) ...<Widget>[
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(AppSpacing.sm),
              decoration: BoxDecoration(
                color: AppColors.danger.withValues(alpha: .10),
                borderRadius: BorderRadius.circular(AppRadius.md),
              ),
              child: Text(
                'Product expired. ${legal.expiryWarning ?? ''}',
                style: const TextStyle(
                  color: AppColors.danger,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ),
            const SizedBox(height: AppSpacing.sm),
          ],
          PrimaryButton(
            label: 'Upload All Sides With Data to Verify',
            icon: Icons.camera_alt_outlined,
            onPressed: onUpload,
            isLoading: isUploading,
          ),
          const SizedBox(height: AppSpacing.xs),
          Text(
            'Select 1–4 photos covering ingredients, nutrition table, and MRP/expiry panels',
            style: AppTypography.bodySmall,
          ),
          const SizedBox(height: AppSpacing.md),
          LayoutBuilder(
            builder: (context, constraints) {
              final fieldWidgets = <Widget>[
                for (final entry in values.entries)
                  _LegalField(
                    label: entry.key,
                    value: entry.value.$2,
                    status: _fieldStatus(
                      entry.key == 'Manufacturer / Importer'
                          ? 'Manufacturer'
                          : entry.key,
                    ),
                    source: _fieldSource(entry.value.$1),
                    confidence: legal.fieldConfidences[entry.value.$1],
                    barcodeOnly: barcodeOnly,
                    onTap:
                        _isUnverifiedRow(
                              entry.key == 'Manufacturer / Importer'
                                  ? 'Manufacturer'
                                  : entry.key,
                              entry.value.$2,
                            ) &&
                            onConfirmField != null &&
                            !isConfirmingField
                        ? () => _confirmValue(
                            context,
                            entry.value.$1,
                            entry.key,
                            entry.value.$2,
                          )
                        : null,
                  ),
              ];
              if (constraints.maxWidth >= 520) {
                final cardWidth = (constraints.maxWidth - AppSpacing.sm) / 2;
                return Wrap(
                  spacing: AppSpacing.sm,
                  runSpacing: AppSpacing.sm,
                  children: <Widget>[
                    for (final item in fieldWidgets)
                      SizedBox(width: cardWidth, child: item),
                  ],
                );
              }
              return Column(
                children: <Widget>[
                  for (var i = 0; i < fieldWidgets.length; i++) ...<Widget>[
                    fieldWidgets[i],
                    if (i < fieldWidgets.length - 1)
                      const SizedBox(height: AppSpacing.sm),
                  ],
                ],
              );
            },
          ),
          const SizedBox(height: AppSpacing.md),
          Text('Mandatory declarations', style: AppTypography.label),
          const SizedBox(height: AppSpacing.xs),
          Wrap(
            spacing: AppSpacing.xs,
            runSpacing: AppSpacing.xs,
            children: <Widget>[
              for (final declaration in legal.mandatoryDeclarations)
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.sm,
                    vertical: AppSpacing.xs,
                  ),
                  decoration: BoxDecoration(
                    color: AppColors.surfaceVariant,
                    borderRadius: BorderRadius.circular(AppRadius.pill),
                  ),
                  child: Text(declaration, style: AppTypography.label),
                ),
            ],
          ),
          if (legal.verifiedFields.isNotEmpty) ...<Widget>[
            const SizedBox(height: AppSpacing.md),
            Text('Verified declarations', style: AppTypography.label),
            const SizedBox(height: AppSpacing.xs),
            for (final field in legal.verifiedFields)
              Padding(
                padding: const EdgeInsets.only(bottom: AppSpacing.xs),
                child: Text('• $field', style: AppTypography.bodySmall),
              ),
          ],
          if (legal.missingRequiredFields.isNotEmpty ||
              legal.failedFields.isNotEmpty) ...<Widget>[
            const SizedBox(height: AppSpacing.md),
            Text(
              legal.status == LegalMetrologyOverallStatus.insufficientData
                  ? 'Fields to verify from the pack photo'
                  : 'Missing and failed fields',
              style: AppTypography.label,
            ),
            for (final field in legal.missingRequiredFields)
              Text('Missing: $field', style: AppTypography.bodySmall),
            for (final field in legal.failedFields)
              Text(
                'Failed: $field',
                style: AppTypography.bodySmall.copyWith(
                  color: AppColors.danger,
                ),
              ),
          ],
          if (legal.isiBisNumber != null ||
              legal.cdscoLicenseNumber != null ||
              legal.vegNonVegMark != null) ...<Widget>[
            const SizedBox(height: AppSpacing.sm),
            Text(
              'ISI/BIS: ${legal.isiBisNumber ?? 'Not available'} · CDSCO: ${legal.cdscoLicenseNumber ?? 'Not available'} · Veg/Non-veg: ${legal.vegNonVegMark ?? 'Not available'}',
              style: AppTypography.bodySmall,
            ),
          ],
          if (legal.checks.isNotEmpty) ...<Widget>[
            const SizedBox(height: AppSpacing.md),
            Text('Clause checks', style: AppTypography.label),
            const SizedBox(height: AppSpacing.xs),
            for (final check in legal.checks)
              Padding(
                padding: const EdgeInsets.only(bottom: AppSpacing.sm),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Row(
                      children: <Widget>[
                        Expanded(
                          child: Text(
                            check.title.isEmpty ? check.clauseId : check.title,
                            style: AppTypography.bodySmall,
                          ),
                        ),
                        StatusBadge(
                          status: _checkBadge(
                            check.checkStatus ?? check.status,
                          ),
                        ),
                      ],
                    ),
                    if (check.extractedValue?.isNotEmpty == true)
                      Text(
                        check.extractedValue!,
                        style: AppTypography.bodySmall,
                      ),
                    if (check.note?.isNotEmpty == true)
                      Text(check.note!, style: AppTypography.bodySmall),
                    if (check.reason?.isNotEmpty == true)
                      Text(check.reason!, style: AppTypography.bodySmall),
                    if (check.confidence?.isNotEmpty == true ||
                        check.source?.isNotEmpty == true)
                      Text(
                        'Confidence: ${check.confidence ?? 'not available'} · Source: ${check.source ?? 'not available'}',
                        style: AppTypography.bodySmall,
                      ),
                  ],
                ),
              ),
          ],
          if (legal.notes?.isNotEmpty == true) ...<Widget>[
            const SizedBox(height: AppSpacing.sm),
            Text(legal.notes!, style: AppTypography.bodySmall),
          ],
          if (legal.rawOcrText?.trim().isNotEmpty == true) ...<Widget>[
            const SizedBox(height: AppSpacing.sm),
            Material(
              color: Colors.transparent,
              child: ExpansionTile(
                tilePadding: EdgeInsets.zero,
                childrenPadding: const EdgeInsets.only(bottom: AppSpacing.sm),
                title: Text(
                  'View extracted OCR text',
                  style: AppTypography.label.copyWith(
                    color: AppColors.secondaryText,
                  ),
                ),
                children: <Widget>[
                  Align(
                    alignment: Alignment.centerLeft,
                    child: Container(
                      width: double.infinity,
                      padding: const EdgeInsets.all(AppSpacing.sm),
                      decoration: BoxDecoration(
                        color: AppColors.surfaceVariant,
                        borderRadius: BorderRadius.circular(AppRadius.md),
                      ),
                      child: Text(
                        legal.rawOcrText!,
                        style: AppTypography.bodySmall,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }

  LegalFieldStatus _fieldStatus(String field) {
    final status = legal.fieldStatuses[field] ?? LegalFieldStatus.missing;
    if (barcodeOnly && status == LegalFieldStatus.missing) {
      return LegalFieldStatus.unableToVerify;
    }
    return status;
  }

  bool _isUnverifiedRow(String label, String? value) {
    final status = _fieldStatus(label);
    if (status == LegalFieldStatus.unableToVerify) return true;
    return status == LegalFieldStatus.missing &&
        (value == null || value.trim().isEmpty);
  }

  String? _fieldSource(String fieldKey) {
    if (legal.fieldSources[fieldKey] != null)
      return legal.fieldSources[fieldKey];
    final matching = legal.checks.where((check) => check.field == fieldKey);
    for (final check in matching) {
      if (check.source == 'user_confirmed') return 'user_confirmed';
    }
    for (final check in matching) {
      if (check.source == 'ocr' || check.source == 'ocr_ai') {
        return check.source;
      }
    }
    for (final check in matching) {
      if (check.source != null && check.source!.isNotEmpty) {
        return check.source;
      }
    }
    return null;
  }

  AppStatus _checkBadge(String status) =>
      switch (status.toLowerCase().replaceAll('_', '')) {
        'pass' || 'compliant' || 'verified' => AppStatus.compliant,
        'fail' || 'noncompliant' => AppStatus.nonCompliant,
        'missing' => AppStatus.informationMissing,
        _ => AppStatus.unableToVerify,
      };
}

class _LegalField extends StatelessWidget {
  const _LegalField({
    required this.label,
    required this.value,
    required this.status,
    required this.barcodeOnly,
    this.source,
    this.confidence,
    this.onTap,
  });

  final String label;
  final String? value;
  final LegalFieldStatus status;
  final bool barcodeOnly;
  final String? source;
  final String? confidence;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final sourceBadge = _buildSourceBadge();

    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(AppRadius.md),
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.all(AppSpacing.sm),
        decoration: BoxDecoration(
          color: AppColors.surfaceVariant,
          borderRadius: BorderRadius.circular(AppRadius.md),
        ),
        child: LayoutBuilder(
          builder: (context, constraints) {
            final fieldName = Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(label, style: AppTypography.label),
                const SizedBox(height: AppSpacing.xs),
                Text(
                  value == null || value!.trim().isEmpty
                      ? barcodeOnly
                            ? 'Not in barcode database — scan back label'
                            : 'Information missing'
                      : value!,
                  style: AppTypography.bodySmall,
                ),
                if (confidence != null)
                  Text(
                    'Confidence: $confidence',
                    style: AppTypography.bodySmall,
                  ),
                if (onTap != null) ...<Widget>[
                  const SizedBox(height: AppSpacing.xs),
                  Row(
                    mainAxisSize: MainAxisSize.min,
                    children: <Widget>[
                      Icon(
                        Icons.edit_outlined,
                        size: 14,
                        color: AppColors.primary,
                      ),
                      const SizedBox(width: 4),
                      Text(
                        'Enter manually',
                        style: AppTypography.bodySmall.copyWith(
                          color: AppColors.primary,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ],
                  ),
                ],
              ],
            );
            final badges = Wrap(
              spacing: AppSpacing.xs,
              runSpacing: AppSpacing.xs,
              alignment: WrapAlignment.end,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: <Widget>[
                StatusBadge(status: LegalMetrologyCard._badge(status)),
                if (sourceBadge != null) sourceBadge,
              ],
            );

            if (constraints.maxWidth < 420) {
              return Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  fieldName,
                  const SizedBox(height: AppSpacing.sm),
                  badges,
                ],
              );
            }
            return Row(
              children: <Widget>[
                Expanded(child: fieldName),
                const SizedBox(width: AppSpacing.sm),
                badges,
              ],
            );
          },
        ),
      ),
    );
  }

  Widget? _buildSourceBadge() {
    if (source == 'web_search' || source == 'off') {
      return _SourceTag(
        label: 'From web · unverified',
        icon: Icons.travel_explore_outlined,
        color: AppColors.warning,
      );
    }
    if (source == 'user_confirmed') {
      return _SourceTag(
        label: 'Manually entered',
        icon: Icons.edit_note,
        color: AppColors.warning,
      );
    }
    if ((source == 'ocr' || source == 'ocr_ai') &&
        status == LegalFieldStatus.compliant) {
      return _SourceTag(
        label: 'OCR verified',
        icon: Icons.document_scanner_outlined,
        color: AppColors.primary,
      );
    }
    return null;
  }
}

class _SourceTag extends StatelessWidget {
  const _SourceTag({
    required this.label,
    required this.icon,
    required this.color,
  });

  final String label;
  final IconData icon;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.sm,
        vertical: AppSpacing.xs,
      ),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(AppRadius.pill),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: <Widget>[
          Icon(icon, size: 14, color: color),
          const SizedBox(width: 4),
          Text(label, style: AppTypography.label.copyWith(color: color)),
        ],
      ),
    );
  }
}
