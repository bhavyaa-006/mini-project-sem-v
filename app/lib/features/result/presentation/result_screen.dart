import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:image_picker/image_picker.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/router/routes.dart';
import '../../../core/network/api_exception.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_radius.dart';
import '../../../core/theme/app_spacing.dart';
import '../../../core/theme/app_typography.dart';
import '../../../shared/widgets/app_card.dart';
import '../../../shared/widgets/error_state.dart';
import '../../../shared/widgets/nutri_score_badge.dart';
import '../../../shared/widgets/product_image.dart';
import '../../../shared/widgets/score_ring.dart';
import '../../../shared/widgets/secondary_button.dart';
import '../../../shared/widgets/skeleton_loader.dart';
import '../../../shared/widgets/status_badge.dart';
import 'widgets/ingredient_summary_card.dart';
import 'widgets/legal_metrology_card.dart';
import 'widgets/verified_uncertain_section.dart';
import 'widgets/why_score_section.dart';
import '../data/models/product.dart';
import '../data/models/safety_models.dart';
import '../data/models/scan_result.dart';
import '../../home/providers/home_provider.dart';
import '../../history/providers/history_provider.dart';
import '../../profile/providers/profile_provider.dart';
import '../../profile/services/personal_warning_service.dart';
import '../../alternatives/data/models/alternative_product.dart';
import '../providers/result_provider.dart';
import '../../scan/data/label_image_helper.dart';
import '../../scan/providers/scan_provider.dart';

class ResultScreen extends ConsumerStatefulWidget {
  const ResultScreen({required this.id, this.initialResult, super.key});

  final String id;
  final ScanResult? initialResult;

  @override
  ConsumerState<ResultScreen> createState() => _ResultScreenState();
}

class _ResultScreenState extends ConsumerState<ResultScreen>
    with SingleTickerProviderStateMixin {
  late final AnimationController _controller;
  late final Animation<double> _fade;
  late final Animation<Offset> _slide;
  bool _isUploadingDataSide = false;
  bool _isConfirmingLegalField = false;
  ScanResult? _analysisResult;

  @override
  void didUpdateWidget(covariant ResultScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.id != widget.id ||
        oldWidget.initialResult != widget.initialResult) {
      _analysisResult = widget.initialResult;
    }
  }

  @override
  void initState() {
    super.initState();
    _analysisResult = widget.initialResult;
    _controller = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 550),
    );
    _fade = CurvedAnimation(parent: _controller, curve: Curves.easeOut);
    _slide = Tween<Offset>(
      begin: const Offset(0, 0.025),
      end: Offset.zero,
    ).animate(CurvedAnimation(parent: _controller, curve: Curves.easeOutCubic));
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  bool _hasLegalMetrologyChanges(
    LegalMetrologyInfo before,
    LegalMetrologyInfo after,
  ) {
    final beforeValues = <String?>[
      before.mrp,
      before.netQuantity,
      before.manufactureDate,
      before.expiryDate,
      before.batchNumber,
      before.manufacturer,
      before.manufacturerAddress,
      before.consumerCareDetails,
      before.countryOfOrigin,
      before.fssaiLicenseNumber,
    ];
    final afterValues = <String?>[
      after.mrp,
      after.netQuantity,
      after.manufactureDate,
      after.expiryDate,
      after.batchNumber,
      after.manufacturer,
      after.manufacturerAddress,
      after.consumerCareDetails,
      after.countryOfOrigin,
      after.fssaiLicenseNumber,
    ];
    for (var i = 0; i < beforeValues.length; i++) {
      if ((beforeValues[i] ?? '').trim() != (afterValues[i] ?? '').trim()) {
        return true;
      }
    }
    if (before.isCompliant != after.isCompliant) return true;
    if (before.fieldStatuses.length != after.fieldStatuses.length) return true;
    for (final entry in after.fieldStatuses.entries) {
      if (before.fieldStatuses[entry.key] != entry.value) return true;
    }
    return false;
  }

  Future<void> _uploadDataSide(ScanResult result) async {
    final source = await showModalBottomSheet<ImageSource>(
      context: context,
      builder: (sheetContext) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: <Widget>[
            ListTile(
              leading: const Icon(Icons.camera_alt_outlined),
              title: const Text('Take Photos (Camera, up to 4)'),
              subtitle: const Text(
                'Snap panels sequentially (ingredients, nutrition, MRP)',
              ),
              onTap: () => Navigator.pop(sheetContext, ImageSource.camera),
            ),
            ListTile(
              leading: const Icon(Icons.photo_library_outlined),
              title: const Text('Choose from Gallery (1–4 Photos)'),
              subtitle: const Text('Select all sides with data in one go'),
              onTap: () => Navigator.pop(sheetContext, ImageSource.gallery),
            ),
          ],
        ),
      ),
    );
    if (source == null || !mounted) return;

    try {
      final preparedPaths = <String>[];
      if (source == ImageSource.gallery) {
        preparedPaths.addAll(
          await pickAndPrepareMultipleLabelImages(maxImages: 4),
        );
      } else {
        while (preparedPaths.length < 4 && mounted) {
          final path = await pickAndPrepareLabelImage(ImageSource.camera);
          if (path == null || !mounted) break;
          preparedPaths.add(path);
          if (preparedPaths.length >= 4) break;
          final addMore = await showDialog<bool>(
            context: context,
            builder: (dialogContext) => AlertDialog(
              title: Text('${preparedPaths.length} panel photo(s) ready'),
              content: const Text(
                'Capture another side of the pack (ingredients, nutrition, or MRP/expiry)?',
              ),
              actions: <Widget>[
                TextButton(
                  onPressed: () => Navigator.pop(dialogContext, false),
                  child: const Text('Upload Now'),
                ),
                ElevatedButton(
                  onPressed: () => Navigator.pop(dialogContext, true),
                  child: const Text('Add Another Side'),
                ),
              ],
            ),
          );
          if (addMore != true) break;
        }
      }
      if (preparedPaths.isEmpty || !mounted) return;
      setState(() => _isUploadingDataSide = true);
      final updated = await ref
          .read(productLookupRepositoryProvider)
          .verifyDataSides(
            labelImagePaths: preparedPaths,
            scanId: result.id.isNotEmpty ? result.id : widget.id,
            barcode: result.product.barcode,
          );
      if (!mounted) return;
      final changed = _hasLegalMetrologyChanges(
        result.legalMetrology,
        updated.legalMetrology,
      );
      setState(() => _analysisResult = updated);
      ref.invalidate(scanResultProvider(widget.id));
      ref.invalidate(historyProvider);
      ref.invalidate(homeDashboardProvider);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            changed
                ? 'Labels updated.'
                : 'No new label declarations could be read from the photo.',
          ),
        ),
      );
    } catch (error) {
      if (!mounted) return;
      final message = error is ApiException
          ? error.message
          : 'The label image could not be uploaded. Please try again.';
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(message)));
    } finally {
      if (mounted) setState(() => _isUploadingDataSide = false);
    }
  }

  Future<bool> _confirmLegalField(String field, String value) async {
    setState(() => _isConfirmingLegalField = true);
    try {
      final updated = await ref
          .read(analysisRepositoryProvider)
          .confirmLegalMetrologyField(
            scanId: widget.id,
            field: field,
            value: value,
          );
      if (!mounted) return false;
      setState(() => _analysisResult = updated);
      ref.invalidate(scanResultProvider(widget.id));
      ref.invalidate(historyProvider);
      ref.invalidate(homeDashboardProvider);
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Declaration confirmed and saved.')),
      );
      return true;
    } catch (error) {
      if (!mounted) return false;
      final message = error is ApiException
          ? error.message
          : 'The declaration could not be saved. Please try again.';
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(message)));
      return false;
    } finally {
      if (mounted) setState(() => _isConfirmingLegalField = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final result = ref.watch(scanResultProvider(widget.id));
    final active = _analysisResult;
    if (active != null) {
      _controller.forward();
      return _ResultDataView(
        result: active,
        onUploadDataSide: () => _uploadDataSide(active),
        isUploadingDataSide: _isUploadingDataSide,
        onConfirmLegalField: _confirmLegalField,
        isConfirmingLegalField: _isConfirmingLegalField,
      );
    }

    return result.when(
      loading: () => const Scaffold(body: SafeArea(child: _ResultSkeleton())),
      error: (error, _) => Scaffold(
        appBar: AppBar(title: const Text('Product result')),
        body: ErrorState(
          message: error is ApiException
              ? error.message
              : 'The product result could not be loaded.',
          onRetry: () => ref.invalidate(scanResultProvider(widget.id)),
        ),
      ),
      data: (scan) {
        if (scan == null) {
          return Scaffold(
            appBar: AppBar(title: const Text('Product result')),
            body: ErrorState(
              message: 'This product result is not available.',
              onRetry: () => ref.invalidate(scanResultProvider(widget.id)),
            ),
          );
        }
        _analysisResult ??= scan;
        _controller.forward();
        return _ResultDataView(
          result: scan,
          onUploadDataSide: () => _uploadDataSide(scan),
          isUploadingDataSide: _isUploadingDataSide,
          onConfirmLegalField: _confirmLegalField,
          isConfirmingLegalField: _isConfirmingLegalField,
        );
      },
    );
  }
}

class _ResultDataView extends StatelessWidget {
  const _ResultDataView({
    required this.result,
    required this.onUploadDataSide,
    required this.isUploadingDataSide,
    required this.onConfirmLegalField,
    required this.isConfirmingLegalField,
  });

  final ScanResult result;
  final VoidCallback onUploadDataSide;
  final bool isUploadingDataSide;
  final Future<bool> Function(String field, String value) onConfirmLegalField;
  final bool isConfirmingLegalField;

  @override
  Widget build(BuildContext context) {
    final parent = context.findAncestorStateOfType<_ResultScreenState>();

    return Scaffold(
      body: CustomScrollView(
        slivers: <Widget>[
          SliverAppBar(
            expandedHeight: 196,
            pinned: true,
            backgroundColor: AppColors.background,
            foregroundColor: AppColors.text,
            flexibleSpace: LayoutBuilder(
              builder: (context, constraints) {
                final topPadding = MediaQuery.paddingOf(context).top;
                final maxHeight = topPadding + 196;
                final minHeight = topPadding + kToolbarHeight;
                final collapseRatio =
                    ((constraints.biggest.height - minHeight) /
                            (maxHeight - minHeight))
                        .clamp(0.0, 1.0);
                final isCollapsed = collapseRatio <= 0.25;
                return FlexibleSpaceBar(
                  collapseMode: CollapseMode.pin,
                  titlePadding: const EdgeInsets.only(
                    left: 56,
                    right: 16,
                    bottom: 14,
                  ),
                  title: IgnorePointer(
                    child: AnimatedOpacity(
                      duration: const Duration(milliseconds: 150),
                      opacity: isCollapsed ? 1.0 : 0.0,
                      child: Text(
                        result.product.name.isNotEmpty
                            ? result.product.name
                            : (result.ingredients.isNotEmpty
                                  ? 'Label Scan Result'
                                  : 'Not Identified'),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: AppTypography.title,
                      ),
                    ),
                  ),
                  background: DecoratedBox(
                    decoration: const BoxDecoration(
                      color: AppColors.background,
                    ),
                    child: SafeArea(
                      bottom: false,
                      child: Opacity(
                        opacity: collapseRatio,
                        child: Center(
                          child: Padding(
                            padding: const EdgeInsets.only(
                              top: AppSpacing.sm,
                              bottom: AppSpacing.md,
                            ),
                            child: ProductImage(
                              imageUrl: result.product.imageUrl,
                              size: 112,
                            ),
                          ),
                        ),
                      ),
                    ),
                  ),
                );
              },
            ),
          ),
          SliverToBoxAdapter(
            child: FadeTransition(
              opacity: parent?._fade ?? const AlwaysStoppedAnimation<double>(1),
              child: SlideTransition(
                position:
                    parent?._slide ??
                    const AlwaysStoppedAnimation<Offset>(Offset.zero),
                child: Padding(
                  padding: const EdgeInsets.all(AppSpacing.md),
                  child: Center(
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 720),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: <Widget>[
                          _ProductIdentity(result: result),
                          if (result.enrichmentStatus == 'applied' ||
                              result.extractionPath == 'tesseract_fallback' ||
                              result.missingPanelsHint.isNotEmpty) ...<Widget>[
                            const SizedBox(height: AppSpacing.sm),
                            AppCard(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: <Widget>[
                                  if (result.enrichmentStatus == 'applied')
                                    const Text('Some details are from web sources and are unverified.'),
                                  if (result.enrichmentNote != null)
                                    Text(result.enrichmentNote!),
                                  if (result.isUnverifiedWebData)
                                    const Text('From web, unverified'),
                                  for (final field in result.fieldSources.entries.where((entry) => entry.value == 'web_search'))
                                    Text('${field.key.replaceAll('_', ' ')} · from web, unverified'),
                                  if (result.enrichmentSources.isNotEmpty)
                                    Text('Sources: ${result.enrichmentSources.join(', ')}'),
                                  if (result.extractionPath == 'tesseract_fallback')
                                    Text(result.extractionNote ?? 'Text was read with Tesseract and may be incomplete.'),
                                  if (result.missingPanelsHint.isNotEmpty)
                                    const Text('Scan the back panel for ingredients and legal details.'),
                                ],
                              ),
                            ),
                          ],
                          const SizedBox(height: AppSpacing.md),
                          _SafetySection(result: result),
                          if (result.product.category ==
                              ProductCategory.food) ...<Widget>[
                            const SizedBox(height: AppSpacing.md),
                            _FoodScoreSection(result: result),
                          ] else if (result.product.category ==
                              ProductCategory.cosmetic) ...<Widget>[
                            const SizedBox(height: AppSpacing.md),
                            _CosmeticScoreSection(result: result),
                          ],
                          const SizedBox(height: AppSpacing.md),
                          _AlternativesSection(result: result),
                          const SizedBox(height: AppSpacing.md),
                          _WarningSection(result: result),
                          const SizedBox(height: AppSpacing.md),
                          if (result.productExpired) ...<Widget>[
                            AppCard(
                              child: Text(
                                'Product expired. ${result.expiryWarning ?? ''}',
                                style: AppTypography.title.copyWith(
                                  color: AppColors.danger,
                                ),
                              ),
                            ),
                            const SizedBox(height: AppSpacing.md),
                          ],
                          LegalMetrologyCard(
                            legal: result.legalMetrology,
                            category: result.product.category,
                            barcodeOnly: result.product.barcode.isNotEmpty,
                            onUpload: onUploadDataSide,
                            isUploading: isUploadingDataSide,
                            onConfirmField: onConfirmLegalField,
                            isConfirmingField: isConfirmingLegalField,
                          ),
                          const SizedBox(height: AppSpacing.md),
                          WhyScoreSection(
                            explanation: result.explanation,
                            category: result.product.category,
                          ),
                          const SizedBox(height: AppSpacing.md),
                          VerifiedUncertainSection(
                            explanation: result.explanation,
                          ),
                          const SizedBox(height: AppSpacing.md),
                          IngredientSummaryCard(
                            ingredients: result.ingredients,
                            productId: result.id,
                            category: result.product.category,
                          ),
                          if (result.id.isNotEmpty) ...<Widget>[
                            const SizedBox(height: AppSpacing.md),
                            SecondaryButton(
                              label: 'View PDF report',
                              icon: Icons.picture_as_pdf_outlined,
                              onPressed: () => context.push(
                                AppRoutes.pdfReportPath(result.id),
                              ),
                            ),
                          ],
                          const SizedBox(height: AppSpacing.md),
                          const _Disclaimer(),
                          const SizedBox(height: AppSpacing.xl),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _ProductIdentity extends StatelessWidget {
  const _ProductIdentity({required this.result});

  final ScanResult result;

  @override
  Widget build(BuildContext context) {
    final isGenuinelyEmpty =
        result.product.name.isEmpty && result.ingredients.isEmpty;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Text(
          result.product.name.isNotEmpty
              ? result.product.name
              : (result.ingredients.isNotEmpty
                    ? 'Label Scan Result'
                    : 'Not Identified'),
          style: AppTypography.headline,
        ),
        const SizedBox(height: AppSpacing.xs),
        Text(
          result.product.brand.isNotEmpty
              ? result.product.brand
              : (isGenuinelyEmpty
                    ? 'Brand not identified'
                    : 'Brand unavailable'),
          style: AppTypography.bodySmall,
        ),
        const SizedBox(height: AppSpacing.sm),
        Wrap(
          spacing: AppSpacing.xs,
          runSpacing: AppSpacing.xs,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Container(
              padding: const EdgeInsets.symmetric(
                horizontal: AppSpacing.sm,
                vertical: AppSpacing.xs,
              ),
              decoration: BoxDecoration(
                color: AppColors.mint,
                borderRadius: BorderRadius.circular(AppRadius.pill),
              ),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: <Widget>[
                  Icon(
                    switch (result.product.category) {
                      ProductCategory.food => Icons.restaurant_outlined,
                      ProductCategory.cosmetic => Icons.spa_outlined,
                      ProductCategory.unknown => Icons.help_outline,
                    },
                    size: 14,
                    color: AppColors.primary,
                  ),
                  const SizedBox(width: AppSpacing.xs),
                  Text(
                    switch (result.product.category) {
                      ProductCategory.food => 'Food',
                      ProductCategory.cosmetic => 'Cosmetics',
                      ProductCategory.unknown => isGenuinelyEmpty
                          ? 'Category not identified'
                          : 'Category unavailable',
                    },
                    style: AppTypography.label.copyWith(
                      color: AppColors.primary,
                    ),
                  ),
                ],
              ),
            ),
            if (result.isUnverifiedWebResult ||
                result.dataSource == 'web_search' ||
                result.source == 'web_search')
              _WebSearchProvenanceBadge(sourceUrls: result.sourceUrls),
          ],
        ),
        if (result.listedPrice != null) ...<Widget>[
          const SizedBox(height: AppSpacing.sm),
          Text(
            'Listed price (unverified): ${result.listedPrice}',
            style: AppTypography.bodySmall,
          ),
        ],
        if (result.sourceUrls.isNotEmpty) ...<Widget>[
          const SizedBox(height: AppSpacing.sm),
          Text('Sources', style: AppTypography.label),
          for (final url in result.sourceUrls)
            SelectableText(
              url,
              style: AppTypography.bodySmall.copyWith(color: AppColors.primary),
            ),
        ],
        for (final entry in result.fieldSources.entries.where(
          (entry) => entry.value == 'web_search' || entry.value == 'off',
        ))
          Text(
            '${entry.key}: from web',
            style: AppTypography.bodySmall.copyWith(color: AppColors.warning),
          ),
        if (result.fieldConfidences.isNotEmpty)
          Text(
            'Field confidence: ${result.fieldConfidences.entries.map((entry) => '${entry.key}: ${entry.value}').join(' · ')}',
            style: AppTypography.bodySmall,
          ),
      ],
    );
  }
}

class _WebSearchProvenanceBadge extends StatelessWidget {
  const _WebSearchProvenanceBadge({required this.sourceUrls});

  final List<String> sourceUrls;

  @override
  Widget build(BuildContext context) {
    final domains = <String>{
      for (final raw in sourceUrls)
        if (Uri.tryParse(raw)?.host.isNotEmpty ?? false)
          Uri.parse(raw).host.replaceFirst(RegExp(r'^www\.'), ''),
    }.take(3).toList();
    final label = domains.isEmpty
        ? 'Unverified, from web sources'
        : 'Unverified, from web sources (${domains.join(', ')})';

    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.sm,
        vertical: AppSpacing.xs,
      ),
      decoration: BoxDecoration(
        color: AppColors.surface,
        borderRadius: BorderRadius.circular(AppRadius.pill),
        border: Border.all(color: AppColors.primary.withValues(alpha: 0.35)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          const Icon(
            Icons.travel_explore_outlined,
            size: 14,
            color: AppColors.primary,
          ),
          const SizedBox(width: AppSpacing.xs),
          Flexible(
            child: Text(
              label,
              style: AppTypography.label.copyWith(color: AppColors.primary),
              overflow: TextOverflow.ellipsis,
            ),
          ),
        ],
      ),
    );
  }
}

class _SafetySection extends StatelessWidget {
  const _SafetySection({required this.result});

  final ScanResult result;

  @override
  Widget build(BuildContext context) {
    final status = result.safetyClassification == SafetyClassification.safe
        ? AppStatus.safe
        : result.safetyClassification == SafetyClassification.needsAttention
        ? AppStatus.needsAttention
        : result.safetyClassification == SafetyClassification.flagged
        ? AppStatus.flagged
        : AppStatus.informationMissing;

    final summary = switch (result.safetyClassification) {
      SafetyClassification.safe =>
        result.summary.isNotEmpty
            ? result.summary
            : 'No listed hazards were matched in the available ingredient and product data.',
      SafetyClassification.needsAttention =>
        result.summary.isNotEmpty
            ? result.summary
            : 'Some details need attention before use.',
      SafetyClassification.flagged =>
        result.summary.isNotEmpty
            ? result.summary
            : 'This result contains points to review.',
      SafetyClassification.unknown =>
        result.summary.isNotEmpty
            ? result.summary
            : 'The available information is incomplete.',
    };

    return AppCard(
      child: LayoutBuilder(
        builder: (context, constraints) {
          final ring = ScoreRing(
            score: result.overallSafetyScore,
            label: 'Safety score',
          );
          final summaryBullets = _splitSummaryBullets(summary);
          final details = Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: <Widget>[
              Text('Overall safety', style: AppTypography.title),
              const SizedBox(height: AppSpacing.sm),
              StatusBadge(status: status),
              if (result.scoreStatus == 'insufficient_data') ...<Widget>[
                const SizedBox(height: AppSpacing.sm),
                Text(
                  'Insufficient data',
                  style: AppTypography.title.copyWith(color: AppColors.warning),
                ),
                if (result.scoreReason?.isNotEmpty == true)
                  Text(result.scoreReason!, style: AppTypography.bodySmall),
                if (result.missingScoreFields.isNotEmpty)
                  Text(
                    'Missing: ${result.missingScoreFields.join(', ')}',
                    style: AppTypography.bodySmall,
                  ),
              ],
              Text(
                'Confidence: ${result.scoreConfidence ?? 'not available'} · Source: ${result.scoreSource == 'web_enriched' ? 'Based on web-sourced data' : result.scoreSource ?? 'not available'}',
                style: AppTypography.bodySmall,
              ),
              for (final assumption in result.scoreAssumptions)
                Text('Assumption: $assumption', style: AppTypography.bodySmall),
              for (final factor in result.scoreFactors)
                Text(
                  '${factor['factor'] ?? 'Score factor'} (${factor['impact'] ?? 'neutral'}): ${factor['detail'] ?? ''}${factor['points'] == null ? '' : ' · ${factor['points']} points'}',
                  style: AppTypography.bodySmall,
                ),
              const SizedBox(height: AppSpacing.sm),
              for (var i = 0; i < summaryBullets.length; i++) ...<Widget>[
                _SummaryBulletRow(text: summaryBullets[i]),
                if (i < summaryBullets.length - 1)
                  const SizedBox(height: AppSpacing.xs),
              ],
            ],
          );

          if (constraints.maxWidth < 420) {
            return Column(
              children: <Widget>[
                ring,
                const SizedBox(height: AppSpacing.sm),
                details,
              ],
            );
          }
          return Row(
            children: <Widget>[
              ring,
              const SizedBox(width: AppSpacing.lg),
              Expanded(child: details),
            ],
          );
        },
      ),
    );
  }
}

class _FoodScoreSection extends StatelessWidget {
  const _FoodScoreSection({required this.result});

  final ScanResult result;

  @override
  Widget build(BuildContext context) {
    if (result.nutriScore == null && result.nutritionFacts.isEmpty) {
      return const SizedBox.shrink();
    }
    final grade = result.nutriScore?.name.toUpperCase();
    const labels = <String, String>{
      'energy_kcal': 'Energy (kcal / 100 g)',
      'proteins_g': 'Protein (g / 100 g)',
      'protein_g': 'Protein (g / 100 g)',
      'fat_g': 'Fat (g / 100 g)',
      'total_fat_g': 'Fat (g / 100 g)',
      'saturated_fat_g': 'Saturated fat (g / 100 g)',
      'carbohydrates_g': 'Carbohydrates (g / 100 g)',
      'sugars_g': 'Sugars (g / 100 g)',
      'fiber_g': 'Fibre (g / 100 g)',
      'salt_g': 'Salt (g / 100 g)',
      'sodium_mg': 'Sodium (mg / 100 g)',
    };

    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          if (grade != null)
            Row(
              children: <Widget>[
                NutriScoreBadge(grade: grade),
                const SizedBox(width: AppSpacing.md),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      Text('Nutri-Score', style: AppTypography.title),
                      const SizedBox(height: AppSpacing.xs),
                      Text(
                        'Grade $grade — overall food nutritional rating.',
                        style: AppTypography.bodySmall,
                      ),
                    ],
                  ),
                ),
              ],
            ),
          if (grade != null && result.nutritionFacts.isNotEmpty)
            const SizedBox(height: AppSpacing.md),
          if (result.nutritionFacts.isNotEmpty) ...<Widget>[
            Text('Nutrition per 100 g', style: AppTypography.title),
            const SizedBox(height: AppSpacing.sm),
            for (final entry in result.nutritionFacts.entries)
              Padding(
                padding: const EdgeInsets.only(bottom: AppSpacing.xs),
                child: Row(
                  children: <Widget>[
                    Expanded(
                      child: Text(
                        labels[entry.key] ?? entry.key.replaceAll('_', ' '),
                        style: AppTypography.bodySmall,
                      ),
                    ),
                    Text(
                      entry.value.toStringAsFixed(1),
                      style: AppTypography.label,
                    ),
                  ],
                ),
              ),
          ],
        ],
      ),
    );
  }
}

class _AlternativesSection extends StatelessWidget {
  const _AlternativesSection({required this.result});

  final ScanResult result;

  @override
  Widget build(BuildContext context) {
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Text('Recommended alternatives', style: AppTypography.title),
          const SizedBox(height: AppSpacing.sm),
          if (result.alternatives.isEmpty)
            Text(
              result.alternativesStatus == 'none_found'
                  ? 'No alternatives found. ${result.alternativesReason ?? ''}'
                  : 'Insufficient data for alternatives. ${result.alternativesReason ?? ''}',
              style: AppTypography.bodySmall,
            ),
          for (final alternative in result.alternatives)
            _AlternativeRow(alternative: alternative),
          TextButton(
            onPressed: () => context.push(
              AppRoutes.alternativesPath(
                result.product.id ?? result.product.barcode,
              ),
            ),
            child: const Text('Compare alternatives'),
          ),
        ],
      ),
    );
  }
}

class _AlternativeRow extends StatelessWidget {
  const _AlternativeRow({required this.alternative});

  final AlternativeProduct alternative;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: AppSpacing.xs),
      child: Row(
        children: <Widget>[
          ProductImage(imageUrl: alternative.product.imageUrl, size: 48),
          const SizedBox(width: AppSpacing.sm),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(alternative.product.name, style: AppTypography.label),
                Text(alternative.reason, style: AppTypography.bodySmall),
                for (final item in alternative.whyBetter)
                  Text('Why better: $item', style: AppTypography.bodySmall),
                for (final item in alternative.tradeOffs)
                  Text('Trade-off: $item', style: AppTypography.bodySmall),
                if (alternative.unverifiedFields.isNotEmpty)
                  Text(
                    'Unverified: ${alternative.unverifiedFields.join(', ')}',
                    style: AppTypography.bodySmall,
                  ),
                if (alternative.pricePerUnit != null)
                  Text(
                    'Price per unit: ${alternative.pricePerUnit} ${alternative.priceUnit ?? ''}',
                    style: AppTypography.bodySmall,
                  ),
                if (alternative.complianceStatus != null)
                  Text(
                    'Compliance: ${alternative.complianceStatus}',
                    style: AppTypography.bodySmall,
                  ),
                if (alternative.subCategory != null)
                  Text(
                    'Sub-category: ${alternative.subCategory}',
                    style: AppTypography.bodySmall,
                  ),
                if (alternative.dataSource != null)
                  Text(
                    'Source: ${alternative.dataSource}',
                    style: AppTypography.bodySmall,
                  ),
              ],
            ),
          ),
          const SizedBox(width: AppSpacing.sm),
          Text('${alternative.safetyScore}', style: AppTypography.title),
        ],
      ),
    );
  }
}

class _CosmeticScoreSection extends StatelessWidget {
  const _CosmeticScoreSection({required this.result});

  final ScanResult result;

  @override
  Widget build(BuildContext context) {
    final score =
        result.cosmeticSafetyScore?.value ?? result.overallSafetyScore;
    final attentionInci = result.ingredients
        .where(
          (item) =>
              item.classification == SafetyClassification.flagged ||
              item.classification == SafetyClassification.needsAttention,
        )
        .toList(growable: false);
    final complianceSummary = result.legalMetrology.isCompliant
        ? 'CDSCO & Legal Metrology: Mandatory pack declarations verified.'
        : 'CDSCO & Legal Metrology: ${result.legalMetrology.mandatoryDeclarations.length} declaration(s) flagged or awaiting label verification.';

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        if (score != null) ...<Widget>[
          AppCard(
            child: Row(
              children: <Widget>[
                ScoreRing(score: score, label: 'Cosmetic'),
                const SizedBox(width: AppSpacing.md),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      Text('Cosmetic Safety Score', style: AppTypography.title),
                      const SizedBox(height: AppSpacing.xs),
                      Text(
                        '$score out of 100 — based on INCI formulation and cosmetic safety analysis.',
                        style: AppTypography.bodySmall,
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: AppSpacing.md),
        ],
        AppCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Row(
                children: <Widget>[
                  const Icon(
                    Icons.spa_outlined,
                    size: 20,
                    color: AppColors.primary,
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  Expanded(
                    child: Text(
                      'Formulation & Skin/Hair Safety',
                      style: AppTypography.title,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: AppSpacing.sm),
              if (result.flaggedIngredients.isEmpty && attentionInci.isEmpty)
                Text(
                  result.ingredients.isEmpty
                      ? 'No INCI ingredient list available yet — scan the ingredients panel to inspect sulfates, parabens, or allergens.'
                      : 'No flagged or irritant INCI ingredients detected across ${result.ingredients.length} listed ingredient(s).',
                  style: AppTypography.bodySmall,
                )
              else ...<Widget>[
                for (final flag in result.flaggedIngredients)
                  Padding(
                    padding: const EdgeInsets.only(bottom: AppSpacing.xs),
                    child: _InciAlertRow(
                      name: flag.name,
                      detail: flag.reason,
                      isHigh: flag.hazardLevel.toLowerCase() == 'high',
                    ),
                  ),
                for (final ing in attentionInci)
                  if (!result.flaggedIngredients.any(
                    (f) => f.name.toLowerCase() == ing.name.toLowerCase(),
                  ))
                    Padding(
                      padding: const EdgeInsets.only(bottom: AppSpacing.xs),
                      child: _InciAlertRow(
                        name: ing.name,
                        detail: ing.concerns.isNotEmpty
                            ? ing.concerns.first
                            : (ing.warnings.isNotEmpty
                                  ? ing.warnings.first
                                  : 'Review for skin or hair sensitivity.'),
                        isHigh:
                            ing.classification == SafetyClassification.flagged,
                      ),
                    ),
              ],
              const SizedBox(height: AppSpacing.sm),
              _SummaryBulletRow(text: complianceSummary),
            ],
          ),
        ),
      ],
    );
  }
}

class _InciAlertRow extends StatelessWidget {
  const _InciAlertRow({
    required this.name,
    required this.detail,
    required this.isHigh,
  });

  final String name;
  final String detail;
  final bool isHigh;

  @override
  Widget build(BuildContext context) {
    final color = isHigh ? AppColors.danger : AppColors.warning;
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(AppSpacing.sm),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(AppRadius.md),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Icon(
            isHigh ? Icons.error_outline : Icons.warning_amber_rounded,
            size: 16,
            color: color,
          ),
          const SizedBox(width: AppSpacing.sm),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text(name, style: AppTypography.label),
                if (detail.trim().isNotEmpty) ...<Widget>[
                  const SizedBox(height: 2),
                  Text(detail, style: AppTypography.bodySmall),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }
}

List<String> _splitSummaryBullets(String summary) {
  final cleaned = summary.trim();
  if (cleaned.isEmpty) return const <String>[];
  final rawParts = cleaned.split(RegExp(r'\n+|(?<=[.!?])\s+(?=[A-Z0-9])'));
  final seen = <String>{};
  final bullets = <String>[];
  for (final part in rawParts) {
    final item = part.trim();
    if (item.isEmpty) continue;
    final key = item.toLowerCase();
    if (seen.add(key)) {
      bullets.add(item);
    }
  }
  return bullets.isEmpty ? <String>[cleaned] : bullets;
}

class _SummaryBulletRow extends StatelessWidget {
  const _SummaryBulletRow({required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    final lower = text.toLowerCase();
    final isAlert =
        lower.contains('alert') ||
        lower.contains('flagged') ||
        lower.contains('failed') ||
        lower.contains('high ');
    final isPositive =
        lower.contains('compliant') ||
        lower.contains('safe') ||
        lower.contains('nutri-score a') ||
        lower.contains('nutri-score b');
    final icon = isAlert
        ? Icons.warning_amber_rounded
        : isPositive
        ? Icons.check_circle_outline
        : Icons.info_outline;
    final color = isAlert
        ? AppColors.warning
        : isPositive
        ? AppColors.success
        : AppColors.primary;

    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Padding(
          padding: const EdgeInsets.only(top: 2),
          child: Icon(icon, size: 15, color: color),
        ),
        const SizedBox(width: AppSpacing.xs),
        Expanded(child: Text(text, style: AppTypography.bodySmall)),
      ],
    );
  }
}

class _WarningSection extends ConsumerWidget {
  const _WarningSection({required this.result});

  final ScanResult result;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final profile = ref.watch(profileProvider);

    return AppCard(
      child: profile.when(
        loading: () => Text(
          'Checking personal warnings...',
          style: AppTypography.bodySmall,
        ),
        error: (_, __) => Text(
          'Personal warnings could not be loaded.',
          style: AppTypography.bodySmall,
        ),
        data: (data) {
          const service = PersonalWarningService();
          if (!service.isProfileComplete(data)) {
            return Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: <Widget>[
                Text('Personal warnings', style: AppTypography.title),
                const SizedBox(height: AppSpacing.sm),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(AppSpacing.sm),
                  decoration: BoxDecoration(
                    color: AppColors.surfaceVariant,
                    borderRadius: BorderRadius.circular(AppRadius.md),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      Text(
                        'Complete your profile for personalised warnings.',
                        style: AppTypography.body,
                      ),
                      const SizedBox(height: AppSpacing.xs),
                      TextButton(
                        onPressed: () => context.push(AppRoutes.profile),
                        child: const Text('Go to Profile'),
                      ),
                    ],
                  ),
                ),
              ],
            );
          }

          final warnings = service.findWarnings(data, result.ingredients);
          return Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Text('Personal warnings', style: AppTypography.title),
              const SizedBox(height: AppSpacing.sm),
              if (warnings.isEmpty)
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(AppSpacing.sm),
                  decoration: BoxDecoration(
                    color: AppColors.success.withValues(alpha: 0.10),
                    borderRadius: BorderRadius.circular(AppRadius.md),
                  ),
                  child: Row(
                    children: <Widget>[
                      const Icon(
                        Icons.check_circle_outline,
                        color: AppColors.success,
                      ),
                      const SizedBox(width: AppSpacing.sm),
                      Expanded(
                        child: Text(
                          'No personal warnings matched this product.',
                          style: AppTypography.bodySmall,
                        ),
                      ),
                    ],
                  ),
                )
              else
                for (final warning in warnings)
                  Container(
                    width: double.infinity,
                    margin: const EdgeInsets.only(bottom: AppSpacing.sm),
                    padding: const EdgeInsets.all(AppSpacing.sm),
                    decoration: BoxDecoration(
                      color: AppColors.warning.withValues(alpha: 0.12),
                      borderRadius: BorderRadius.circular(AppRadius.md),
                    ),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: <Widget>[
                        const Icon(
                          Icons.warning_amber_rounded,
                          color: AppColors.warning,
                        ),
                        const SizedBox(width: AppSpacing.sm),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: <Widget>[
                              Text(warning.title, style: AppTypography.label),
                              const SizedBox(height: AppSpacing.xs),
                              Text(
                                warning.message,
                                style: AppTypography.bodySmall,
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
            ],
          );
        },
      ),
    );
  }
}

class _Disclaimer extends StatelessWidget {
  const _Disclaimer();

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(AppSpacing.md),
      child: Text(
        'These results are informational and not medical advice. Confirm important concerns with a qualified professional.',
        textAlign: TextAlign.center,
        style: AppTypography.bodySmall,
      ),
    );
  }
}

class _ResultSkeleton extends StatelessWidget {
  const _ResultSkeleton();

  @override
  Widget build(BuildContext context) {
    return SingleChildScrollView(
      padding: const EdgeInsets.all(AppSpacing.md),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: const <Widget>[
          SkeletonLoader(width: 112, height: 112),
          SizedBox(height: AppSpacing.lg),
          SkeletonLoader(width: 220, height: 24),
          SizedBox(height: AppSpacing.sm),
          SkeletonLoader(width: 160, height: 16),
          SizedBox(height: AppSpacing.lg),
          SkeletonLoader(width: double.infinity, height: 180),
          SizedBox(height: AppSpacing.md),
          SkeletonLoader(width: double.infinity, height: 112),
        ],
      ),
    );
  }
}
