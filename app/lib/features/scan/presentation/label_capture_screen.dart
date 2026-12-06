import 'dart:io';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:image_picker/image_picker.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/router/navigation.dart';
import '../../../core/router/routes.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_radius.dart';
import '../../../core/theme/app_sizing.dart';
import '../../../core/theme/app_spacing.dart';
import '../../../core/theme/app_typography.dart';
import '../../../shared/widgets/app_card.dart';
import '../../../shared/widgets/error_state.dart';
import '../../../shared/widgets/primary_button.dart';
import '../../../shared/widgets/secondary_button.dart';
import '../data/label_image_helper.dart';
import '../providers/scan_provider.dart';

class LabelCaptureScreen extends ConsumerStatefulWidget {
  const LabelCaptureScreen({this.initialCategory, super.key});

  final String? initialCategory;

  @override
  ConsumerState<LabelCaptureScreen> createState() => _LabelCaptureScreenState();
}

class _LabelCaptureScreenState extends ConsumerState<LabelCaptureScreen> {
  @override
  void initState() {
    super.initState();
    if (widget.initialCategory != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted) return;
        ref
            .read(labelScanProvider.notifier)
            .setCategoryHint(widget.initialCategory);
      });
    }
  }

  Future<void> _pick(
    BuildContext context,
    ImageSource source, {
    bool append = false,
  }) async {
    try {
      final notifier = ref.read(labelScanProvider.notifier);
      if (source == ImageSource.gallery) {
        final paths = await pickAndPrepareMultipleLabelImages(maxImages: 4);
        if (paths.isEmpty) return;
        if (append) {
          await notifier.addImages(paths);
        } else {
          await notifier.selectImages(paths);
        }
        return;
      }
      final preparedPath = await pickAndPrepareLabelImage(source);
      if (preparedPath == null) return;
      if (append) {
        await notifier.addImages(<String>[preparedPath]);
      } else {
        await notifier.selectImage(preparedPath);
      }
    } catch (_) {
      if (!context.mounted) return;
      ref
          .read(labelScanProvider.notifier)
          .setError(
            source == ImageSource.camera
                ? 'Camera permission was denied or the camera is unavailable.'
                : 'The image could not be opened. Please try another photo.',
          );
    }
  }

  Future<void> _analyse(BuildContext context) async {
    await ref.read(labelScanProvider.notifier).analyse();
    final state = ref.read(labelScanProvider);
    if (!context.mounted) return;

    if (state.status == LabelScanStatus.success && state.result != null) {
      context.push(AppRoutes.scanProcessingPath('label'));
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(labelScanProvider);
    final isCosmeticMode =
        state.categoryHint == 'cosmetic' ||
        (widget.initialCategory?.toLowerCase().startsWith('cosmetic') ?? false);

    return Scaffold(
      appBar: AppBar(
        title: Text(isCosmeticMode ? 'Scan Cosmetic Label' : 'Scan label'),
        leading: IconButton(
          tooltip: 'Back',
          onPressed: () => safeGoBack(context, AppRoutes.scanHub),
          icon: const Icon(Icons.arrow_back),
        ),
      ),
      body: SafeArea(
        child: LayoutBuilder(
          builder: (context, constraints) {
            return SingleChildScrollView(
              padding: const EdgeInsets.all(AppSpacing.md),
              child: Center(
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 620),
                  child: state.status == LabelScanStatus.processing
                      ? _ProcessingView(progress: state.progress)
                      : state.status == LabelScanStatus.error &&
                            state.imagePath != null
                      ? _ErrorWithImageView(
                          state: state,
                          onRetry: () => _analyse(context),
                          onRetake: () =>
                              ref.read(labelScanProvider.notifier).reset(),
                        )
                      : state.status == LabelScanStatus.error
                      ? _ErrorView(
                          message: state.message,
                          onRetry: () =>
                              ref.read(labelScanProvider.notifier).reset(),
                          onGallery: () =>
                              _pick(context, ImageSource.gallery),
                          onBarcode: () =>
                              context.push(AppRoutes.barcodeScanner),
                        )
                      : state.status == LabelScanStatus.selected ||
                            state.status == LabelScanStatus.success
                      ? _PreviewView(
                          imagePaths: state.imagePaths,
                          onAddCamera: () =>
                              _pick(context, ImageSource.camera, append: true),
                          onAddGallery: () =>
                              _pick(context, ImageSource.gallery, append: true),
                          onRemoveAt: (index) =>
                              ref.read(labelScanProvider.notifier).removeImageAt(index),
                          onRetake: () =>
                              ref.read(labelScanProvider.notifier).reset(),
                          onAnalyse: () => _analyse(context),
                        )
                      : _CaptureChoiceView(
                          isCosmeticMode: isCosmeticMode,
                          onCamera: () =>
                              _pick(context, ImageSource.camera),
                          onGallery: () =>
                              _pick(context, ImageSource.gallery),
                        ),
                ),
              ),
            );
          },
        ),
      ),
    );
  }
}

class _CaptureChoiceView extends StatelessWidget {
  const _CaptureChoiceView({
    required this.isCosmeticMode,
    required this.onCamera,
    required this.onGallery,
  });

  final bool isCosmeticMode;
  final VoidCallback onCamera;
  final VoidCallback onGallery;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        if (isCosmeticMode) ...<Widget>[
          Container(
            padding: const EdgeInsets.symmetric(
              horizontal: AppSpacing.sm,
              vertical: AppSpacing.xs,
            ),
            decoration: BoxDecoration(
              color: AppColors.mint,
              borderRadius: BorderRadius.circular(AppRadius.pill),
            ),
            child: Text(
              'Category: Cosmetics (CDSCO / INCI)',
              style: AppTypography.label.copyWith(color: AppColors.primary),
            ),
          ),
          const SizedBox(height: AppSpacing.sm),
        ],
        Text('Choose label photos', style: AppTypography.headline),
        const SizedBox(height: AppSpacing.xs),
        Text(
          'Select 1–4 photos covering ingredients, nutrition table, and MRP/expiry panels',
          style: AppTypography.bodySmall,
        ),
        const SizedBox(height: AppSpacing.lg),
        AppCard(
          onTap: onCamera,
          child: const _CaptureOption(
            icon: Icons.photo_camera_outlined,
            title: 'Take photos (up to 4)',
            explanation: 'Use the camera to snap one or more label panels',
          ),
        ),
        const SizedBox(height: AppSpacing.md),
        AppCard(
          onTap: onGallery,
          child: const _CaptureOption(
            icon: Icons.photo_library_outlined,
            title: 'Choose from gallery (1–4)',
            explanation: 'Select multiple label panels in one go',
          ),
        ),
        const SizedBox(height: AppSpacing.lg),
        const _LabelTips(),
      ],
    );
  }
}

class _CaptureOption extends StatelessWidget {
  const _CaptureOption({
    required this.icon,
    required this.title,
    required this.explanation,
  });

  final IconData icon;
  final String title;
  final String explanation;

  @override
  Widget build(BuildContext context) {
    return Row(
      children: <Widget>[
        Container(
          width: 56,
          height: 56,
          decoration: BoxDecoration(
            color: AppColors.mint,
            borderRadius: BorderRadius.circular(AppRadius.lg),
          ),
          child: Icon(icon, color: AppColors.primary, size: AppSizing.iconLg),
        ),
        const SizedBox(width: AppSpacing.md),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Text(title, style: AppTypography.title),
              const SizedBox(height: AppSpacing.xs),
              Text(explanation, style: AppTypography.bodySmall),
            ],
          ),
        ),
        const Icon(Icons.chevron_right),
      ],
    );
  }
}

class _LabelTips extends StatelessWidget {
  const _LabelTips();

  @override
  Widget build(BuildContext context) {
    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Text('For a good label photo', style: AppTypography.title),
          const SizedBox(height: AppSpacing.sm),
          const _Tip(
            icon: Icons.light_mode_outlined,
            text: 'Use bright, even lighting',
          ),
          const _Tip(
            icon: Icons.square_outlined,
            text: 'Keep the label flat and frame the whole text',
          ),
          const _Tip(
            icon: Icons.wb_sunny_outlined,
            text: 'Avoid glare, shadows and blur',
          ),
        ],
      ),
    );
  }
}

class _Tip extends StatelessWidget {
  const _Tip({required this.icon, required this.text});

  final IconData icon;
  final String text;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: AppSpacing.xs),
      child: Row(
        children: <Widget>[
          Icon(icon, size: AppSizing.iconSm, color: AppColors.primary),
          const SizedBox(width: AppSpacing.sm),
          Expanded(child: Text(text, style: AppTypography.body)),
        ],
      ),
    );
  }
}

class _PreviewView extends StatelessWidget {
  const _PreviewView({
    required this.imagePaths,
    required this.onAddCamera,
    required this.onAddGallery,
    required this.onRemoveAt,
    required this.onRetake,
    required this.onAnalyse,
  });

  final List<String> imagePaths;
  final VoidCallback onAddCamera;
  final VoidCallback onAddGallery;
  final ValueChanged<int> onRemoveAt;
  final VoidCallback onRetake;
  final VoidCallback onAnalyse;

  @override
  Widget build(BuildContext context) {
    final canAddMore = imagePaths.length < LabelScanNotifier.maxPanels;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        Text(
          'Label preview (${imagePaths.length}/${LabelScanNotifier.maxPanels})',
          style: AppTypography.headline,
        ),
        const SizedBox(height: AppSpacing.xs),
        Text(
          'Select 1–4 photos covering ingredients, nutrition table, and MRP/expiry panels',
          style: AppTypography.bodySmall,
        ),
        const SizedBox(height: AppSpacing.md),
        ClipRRect(
          borderRadius: BorderRadius.circular(AppRadius.lg),
          child: AspectRatio(
            aspectRatio: 4 / 3,
            child: Image.file(File(imagePaths.first), fit: BoxFit.cover),
          ),
        ),
        if (imagePaths.length > 1 || canAddMore) ...<Widget>[
          const SizedBox(height: AppSpacing.sm),
          SizedBox(
            height: 82,
            child: ListView.separated(
              scrollDirection: Axis.horizontal,
              itemCount: imagePaths.length,
              separatorBuilder: (_, _) => const SizedBox(width: AppSpacing.xs),
              itemBuilder: (context, index) => Stack(
                children: <Widget>[
                  ClipRRect(
                    borderRadius: BorderRadius.circular(AppRadius.md),
                    child: Image.file(
                      File(imagePaths[index]),
                      width: 82,
                      height: 82,
                      fit: BoxFit.cover,
                    ),
                  ),
                  Positioned(
                    top: 2,
                    right: 2,
                    child: InkWell(
                      onTap: () => onRemoveAt(index),
                      child: Container(
                        padding: const EdgeInsets.all(2),
                        decoration: const BoxDecoration(
                          color: Colors.black54,
                          shape: BoxShape.circle,
                        ),
                        child: const Icon(
                          Icons.close,
                          size: 14,
                          color: Colors.white,
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ],
        if (canAddMore) ...<Widget>[
          const SizedBox(height: AppSpacing.sm),
          Row(
            children: <Widget>[
              Expanded(
                child: SecondaryButton(
                  label: 'Add Camera',
                  icon: Icons.photo_camera_outlined,
                  onPressed: onAddCamera,
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              Expanded(
                child: SecondaryButton(
                  label: 'Add Gallery',
                  icon: Icons.photo_library_outlined,
                  onPressed: onAddGallery,
                ),
              ),
            ],
          ),
        ],
        const SizedBox(height: AppSpacing.md),
        PrimaryButton(
          label: 'Upload All Sides (${imagePaths.length})',
          icon: Icons.auto_awesome_outlined,
          onPressed: onAnalyse,
        ),
        const SizedBox(height: AppSpacing.sm),
        SecondaryButton(
          label: 'Retake All',
          icon: Icons.refresh,
          onPressed: onRetake,
        ),
      ],
    );
  }
}

class _ProcessingView extends StatelessWidget {
  const _ProcessingView({required this.progress});

  final double progress;

  @override
  Widget build(BuildContext context) {
    return ConstrainedBox(
      constraints: const BoxConstraints(minHeight: 420),
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: <Widget>[
          const Icon(
            Icons.document_scanner_outlined,
            size: AppSizing.iconXl,
            color: AppColors.primary,
          ),
          const SizedBox(height: AppSpacing.lg),
          Text('OCR processing', style: AppTypography.headline),
          const SizedBox(height: AppSpacing.sm),
          Text(
            'Reading ingredients and legal information...',
            textAlign: TextAlign.center,
            style: AppTypography.bodySmall,
          ),
          const SizedBox(height: AppSpacing.lg),
          ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 420),
            child: LinearProgressIndicator(
              value: progress,
              minHeight: 8,
              borderRadius: BorderRadius.circular(AppRadius.pill),
              color: AppColors.primary,
              backgroundColor: AppColors.mint,
            ),
          ),
        ],
      ),
    );
  }
}

class _ErrorView extends StatelessWidget {
  const _ErrorView({
    required this.onRetry,
    required this.onGallery,
    required this.onBarcode,
    this.message,
  });

  final String? message;
  final VoidCallback onRetry;
  final VoidCallback onGallery;
  final VoidCallback onBarcode;

  @override
  Widget build(BuildContext context) {
    return Column(
      children: <Widget>[
        ErrorState(
          message: (message != null && message!.trim().isNotEmpty)
              ? message!
              : 'The label photo could not be opened.',
          onRetry: onGallery,
        ),
        const SizedBox(height: AppSpacing.sm),
        SecondaryButton(
          label: 'Scan a barcode instead',
          icon: Icons.qr_code_scanner,
          onPressed: onBarcode,
        ),
        TextButton(onPressed: onRetry, child: const Text('Start over')),
      ],
    );
  }
}

class _ErrorWithImageView extends StatelessWidget {
  const _ErrorWithImageView({
    required this.state,
    required this.onRetry,
    required this.onRetake,
  });

  final LabelScanState state;
  final VoidCallback onRetry;
  final VoidCallback onRetake;

  @override
  Widget build(BuildContext context) {
    return Column(
      children: <Widget>[
        ErrorState(
          message: state.message ?? 'Label analysis failed.',
          onRetry: onRetry,
        ),
        const SizedBox(height: AppSpacing.sm),
        SecondaryButton(
          label: 'Retake',
          icon: Icons.refresh,
          onPressed: onRetake,
        ),
        const SizedBox(height: AppSpacing.sm),
        TextButton(
          onPressed: () => context.push(AppRoutes.barcodeScanner),
          child: const Text('Scan a barcode instead'),
        ),
      ],
    );
  }
}
