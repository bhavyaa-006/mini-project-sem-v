import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/network/api_exception.dart';
import '../../../core/router/routes.dart';
import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_radius.dart';
import '../../../core/theme/app_sizing.dart';
import '../../../core/theme/app_spacing.dart';
import '../../../core/theme/app_typography.dart';
import '../../../shared/widgets/app_card.dart';
import '../../../shared/widgets/empty_state.dart';
import '../../../shared/widgets/error_state.dart';
import '../../../shared/widgets/primary_button.dart';
import '../../../shared/widgets/product_image.dart';
import '../../../shared/widgets/secondary_button.dart';
import '../../../shared/widgets/section_header.dart';
import '../../../shared/widgets/skeleton_loader.dart';
import '../../../shared/widgets/status_badge.dart';
import '../../profile/providers/profile_provider.dart';
import '../../scan/providers/scan_provider.dart';
import '../../result/data/models/scan_result.dart';
import '../../auth/providers/auth_provider.dart';
import '../models/recent_scan.dart';
import '../providers/home_provider.dart';

class HomeScreen extends ConsumerWidget {
  const HomeScreen({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final dashboard = ref.watch(homeDashboardProvider);

    return Scaffold(
      body: SafeArea(
        child: RefreshIndicator(
          onRefresh: () async {
            ref.invalidate(homeDashboardProvider);
            await ref.read(homeDashboardProvider.future);
          },
          child: dashboard.when(
            loading: () => const _HomeSkeleton(),
            error: (error, stackTrace) {
              if (error is ApiException) {
                debugPrint(
                  'Home dashboard request failed '
                  '(HTTP ${error.statusCode ?? 'unknown'}, ${error.code}): '
                  '${error.message}',
                );
              } else {
                debugPrint('Home dashboard request failed: $error');
              }
              debugPrintStack(stackTrace: stackTrace);
              return ErrorState(
                message: 'The dashboard could not be loaded.',
                onRetry: () => ref.invalidate(homeDashboardProvider),
              );
            },
            data: (data) => _HomeDataView(data: data),
          ),
        ),
      ),
    );
  }
}

class _HomeDataView extends ConsumerWidget {
  const _HomeDataView({required this.data});

  final HomeDashboardData data;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return SingleChildScrollView(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.all(AppSpacing.md),
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 720),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              _Header(),
              const SizedBox(height: AppSpacing.lg),
              const _ScanCard(),
              const SizedBox(height: AppSpacing.lg),
              _Statistics(data: data),
              const SizedBox(height: AppSpacing.lg),
              SectionHeader(
                title: 'Recent scans',
                actionLabel: 'See all',
                onAction: () => context.push(AppRoutes.history),
              ),
              const SizedBox(height: AppSpacing.sm),
              if (data.recentScans.isEmpty)
                const AppCard(
                  child: EmptyState(
                    title: 'No recent scans',
                    message:
                        'No scans yet — scan a barcode or upload a label to start.',
                    icon: Icons.document_scanner_outlined,
                  ),
                )
              else
                AppCard(
                  padding: const EdgeInsets.symmetric(vertical: AppSpacing.sm),
                  child: Column(
                    children: <Widget>[
                      for (
                        var index = 0;
                        index < data.recentScans.take(5).length;
                        index++
                      ) ...<Widget>[
                        _RecentScanTile(scan: data.recentScans[index]),
                        if (index < data.recentScans.take(5).length - 1)
                          const Divider(
                            indent: AppSpacing.md,
                            endIndent: AppSpacing.md,
                          ),
                      ],
                    ],
                  ),
                ),
              const SizedBox(height: AppSpacing.lg),
              const SectionHeader(title: 'Helpful reads'),
              const SizedBox(height: AppSpacing.sm),
              const _TipCards(),
              const SizedBox(height: AppSpacing.xl),
            ],
          ),
        ),
      ),
    );
  }
}

class _Header extends ConsumerWidget {
  String _greeting(DateTime now) {
    final hour = now.hour;
    if (hour >= 21 || hour < 5) return 'Good night';
    if (hour < 12) return 'Good morning';
    if (hour < 17) return 'Good afternoon';
    return 'Good evening';
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final profile = ref.watch(profileProvider).asData?.value;
    final authUser = ref.watch(authProvider).user;
    final profileName = profile?.name.trim() ?? '';
    final cachedName = authUser?.name.trim() ?? '';
    final email = profile?.email.trim().isNotEmpty == true
        ? profile!.email.trim()
        : authUser?.email.trim() ?? '';
    final displayName = profileName.isNotEmpty
        ? profileName
        : cachedName.isNotEmpty
        ? cachedName
        : email.split('@').first;
    final initial = displayName.isNotEmpty
        ? displayName.substring(0, 1).toUpperCase()
        : null;

    return Row(
      children: <Widget>[
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Text(_greeting(DateTime.now()), style: AppTypography.bodySmall),
              const SizedBox(height: AppSpacing.xs),
              Text(
                displayName.isEmpty ? 'Welcome' : displayName,
                style: AppTypography.headline,
              ),
            ],
          ),
        ),
        Semantics(
          button: true,
          label: 'Open profile',
          child: InkResponse(
            onTap: () => context.push(AppRoutes.profile),
            radius: AppSizing.iconLg,
            child: CircleAvatar(
              radius: 22,
              backgroundColor: AppColors.mint,
              foregroundColor: AppColors.primary,
              child: initial == null
                  ? const Icon(Icons.person_outline)
                  : Text(initial),
            ),
          ),
        ),
      ],
    );
  }
}

class _ScanCard extends ConsumerStatefulWidget {
  const _ScanCard();

  @override
  ConsumerState<_ScanCard> createState() => _ScanCardState();
}

class _ScanCardState extends ConsumerState<_ScanCard> {
  final _query = TextEditingController();
  bool _searching = false;

  @override
  void dispose() {
    _query.dispose();
    super.dispose();
  }

  Future<void> _search() async {
    final query = _query.text.trim();
    if (query.isEmpty || _searching) return;
    setState(() => _searching = true);
    try {
      final result = await ref
          .read(productLookupRepositoryProvider)
          .analyseByName(query);
      if (!mounted) return;
      if (result.resolutionStatus == 'ambiguous' &&
          result.candidates.isNotEmpty) {
        final selected = await showDialog<SearchCandidate>(
          context: context,
          builder: (dialogContext) => AlertDialog(
            title: const Text('Did you mean?'),
            content: SizedBox(
              width: 420,
              child: ListView(
                shrinkWrap: true,
                children: [
                  for (final candidate in result.candidates)
                    ListTile(
                      title: Text(candidate.name),
                      subtitle: Text(
                        [
                          candidate.brand,
                          candidate.variant,
                          candidate.size,
                        ].where((s) => s?.isNotEmpty == true).join(' · '),
                      ),
                      onTap: () => Navigator.pop(dialogContext, candidate),
                    ),
                ],
              ),
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(dialogContext),
                child: const Text('Cancel'),
              ),
            ],
          ),
        );
        if (selected == null || !mounted) return;
        final resolved = await ref
            .read(productLookupRepositoryProvider)
            .analyseByName(
              query,
              category: selected.category ?? 'auto',
              candidate: selected.toJson(),
            );
        if (!mounted) return;
        context.push(AppRoutes.productResultPath(resolved.id), extra: resolved);
      } else {
        context.push(AppRoutes.productResultPath(result.id), extra: result);
      }
    } on ApiException catch (error) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            error.code == 'not_found'
                ? 'No matching product found.'
                : error.message,
          ),
        ),
      );
    } catch (_) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Product search failed. Please try again.'),
        ),
      );
    } finally {
      if (mounted) setState(() => _searching = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(AppSpacing.lg),
      decoration: BoxDecoration(
        color: AppColors.mint,
        borderRadius: BorderRadius.circular(AppRadius.lg),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Text('Your products.\nYour safety.', style: AppTypography.headline),
          const SizedBox(height: AppSpacing.xs),
          Text(
            'Check what goes on or into your body.',
            style: AppTypography.bodySmall,
          ),
          const SizedBox(height: AppSpacing.md),
          Row(
            children: <Widget>[
              Expanded(
                child: TextField(
                  controller: _query,
                  textInputAction: TextInputAction.search,
                  onSubmitted: (_) => _search(),
                  decoration: const InputDecoration(
                    prefixIcon: Icon(Icons.search),
                    hintText: 'Search product name',
                  ),
                ),
              ),
              const SizedBox(width: AppSpacing.sm),
              IconButton.filled(
                onPressed: _searching ? null : _search,
                icon: _searching
                    ? const SizedBox.square(
                        dimension: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Icon(Icons.arrow_forward),
                tooltip: 'Search product',
              ),
            ],
          ),
          const SizedBox(height: AppSpacing.md),
          LayoutBuilder(
            builder: (context, constraints) {
              final stacked = constraints.maxWidth < 420;
              final barcode = PrimaryButton(
                label: 'Scan Barcode',
                icon: Icons.qr_code_scanner,
                onPressed: () => context.push(AppRoutes.barcodeScanner),
              );
              final upload = SecondaryButton(
                label: 'Upload Label',
                icon: Icons.upload_outlined,
                onPressed: () => context.push(AppRoutes.labelScanner),
              );
              if (stacked) {
                return Column(
                  children: <Widget>[
                    barcode,
                    const SizedBox(height: AppSpacing.sm),
                    upload,
                  ],
                );
              }
              return Row(
                children: <Widget>[
                  Expanded(child: barcode),
                  const SizedBox(width: AppSpacing.sm),
                  Expanded(child: upload),
                ],
              );
            },
          ),
        ],
      ),
    );
  }
}

class _Statistics extends StatelessWidget {
  const _Statistics({required this.data});

  final HomeDashboardData data;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final width = (constraints.maxWidth - AppSpacing.sm) / 2;
        return Wrap(
          spacing: AppSpacing.sm,
          runSpacing: AppSpacing.sm,
          children: <Widget>[
            SizedBox(
              width: width,
              child: _StatTile(
                value: '${data.totalScans}',
                label: 'Total scans',
                icon: Icons.document_scanner_outlined,
                color: AppColors.primary,
              ),
            ),
            SizedBox(
              width: width,
              child: _StatTile(
                value: '${data.safeProducts}',
                label: 'Safe',
                icon: Icons.check_circle_outline,
                color: AppColors.success,
              ),
            ),
            SizedBox(
              width: width,
              child: _StatTile(
                value: '${data.needingAttention}',
                label: 'Attention',
                icon: Icons.warning_amber_rounded,
                color: AppColors.warning,
              ),
            ),
            SizedBox(
              width: width,
              child: _StatTile(
                value: '${data.flaggedProducts}',
                label: 'Flagged',
                icon: Icons.cancel_outlined,
                color: AppColors.danger,
              ),
            ),
          ],
        );
      },
    );
  }
}

class _StatTile extends StatelessWidget {
  const _StatTile({
    required this.value,
    required this.label,
    required this.icon,
    required this.color,
  });

  final String value;
  final String label;
  final IconData icon;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return AppCard(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.sm,
        vertical: AppSpacing.md,
      ),
      child: Column(
        children: <Widget>[
          Icon(icon, color: color, size: AppSizing.iconMd),
          const SizedBox(height: AppSpacing.xs),
          Text(value, style: AppTypography.headline),
          const SizedBox(height: AppSpacing.xs),
          Text(
            label,
            textAlign: TextAlign.center,
            style: AppTypography.bodySmall,
            maxLines: 2,
          ),
        ],
      ),
    );
  }
}

class _RecentScanTile extends StatelessWidget {
  const _RecentScanTile({required this.scan});

  final RecentScan scan;

  @override
  Widget build(BuildContext context) {
    return InkWell(
      onTap: () => context.push(AppRoutes.productResultPath(scan.id)),
      child: Padding(
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.md,
          vertical: AppSpacing.sm,
        ),
        child: Row(
          children: <Widget>[
            ProductImage(imageUrl: scan.imageUrl, size: 56),
            const SizedBox(width: AppSpacing.sm),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  Text(
                    scan.name,
                    style: AppTypography.title,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                  const SizedBox(height: AppSpacing.xs),
                  StatusBadge(status: scan.status),
                ],
              ),
            ),
            const SizedBox(width: AppSpacing.sm),
            Text(scan.score?.toString() ?? '—', style: AppTypography.title),
            const SizedBox(width: AppSpacing.xs),
            const Icon(Icons.chevron_right, color: AppColors.secondaryText),
          ],
        ),
      ),
    );
  }
}

class _TipCards extends StatelessWidget {
  const _TipCards();

  static const tips = <Map<String, String>>[
    {
      'title': 'Read the whole label',
      'body':
          'Check serving size, ingredient order and the full ingredient list. Ingredients near the top make up more of the product.',
    },
    {
      'title': 'Know your allergens',
      'body':
          'Keep a personal allergy list and check both the ingredient list and allergy statements every time.',
    },
    {
      'title': 'Compare, do not guess',
      'body':
          'Use alternatives and safety scores as guidance, then check your own health needs and verified product details.',
    },
  ];

  void _openTip(BuildContext context, Map<String, String> tip) {
    showModalBottomSheet<void>(
      context: context,
      builder: (context) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(AppSpacing.lg),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Text(tip['title']!, style: AppTypography.headline),
              const SizedBox(height: AppSpacing.sm),
              Text(tip['body']!, style: AppTypography.body),
              const SizedBox(height: AppSpacing.lg),
              PrimaryButton(
                label: 'Done',
                onPressed: () => Navigator.of(context).pop(),
              ),
            ],
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      height: 128,
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        itemCount: tips.length,
        separatorBuilder: (context, index) =>
            const SizedBox(width: AppSpacing.sm),
        itemBuilder: (context, index) {
          final tip = tips[index];
          return SizedBox(
            width: 240,
            child: AppCard(
              onTap: () => _openTip(context, tip),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: <Widget>[
                  const Icon(Icons.lightbulb_outline, color: AppColors.primary),
                  const SizedBox(height: AppSpacing.sm),
                  Text(
                    tip['title']!,
                    style: AppTypography.title,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                ],
              ),
            ),
          );
        },
      ),
    );
  }
}

class _HomeSkeleton extends StatelessWidget {
  const _HomeSkeleton();

  @override
  Widget build(BuildContext context) {
    return SingleChildScrollView(
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.all(AppSpacing.md),
      child: const Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          SkeletonLoader(width: 180, height: 24),
          SizedBox(height: AppSpacing.lg),
          SkeletonLoader(width: double.infinity, height: 180),
          SizedBox(height: AppSpacing.lg),
          Row(
            children: <Widget>[
              Expanded(child: SkeletonLoader(height: 100)),
              SizedBox(width: AppSpacing.sm),
              Expanded(child: SkeletonLoader(height: 100)),
              SizedBox(width: AppSpacing.sm),
              Expanded(child: SkeletonLoader(height: 100)),
            ],
          ),
          SizedBox(height: AppSpacing.lg),
          SkeletonLoader(width: 180, height: 24),
          SizedBox(height: AppSpacing.sm),
          SkeletonLoader(width: double.infinity, height: 72),
          SizedBox(height: AppSpacing.sm),
          SkeletonLoader(width: double.infinity, height: 72),
        ],
      ),
    );
  }
}
