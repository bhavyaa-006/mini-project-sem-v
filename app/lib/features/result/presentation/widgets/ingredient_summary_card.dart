import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../../../core/router/routes.dart';
import '../../../../core/theme/app_spacing.dart';
import '../../../../core/theme/app_typography.dart';
import '../../../../shared/widgets/app_card.dart';
import '../../../../shared/widgets/primary_button.dart';
import '../../../../shared/widgets/status_badge.dart';
import '../../data/models/product.dart';
import '../../data/models/safety_models.dart';

class IngredientSummaryCard extends ConsumerWidget {
  const IngredientSummaryCard({
    required this.ingredients,
    required this.productId,
    this.category,
    super.key,
  });

  final List<Ingredient> ingredients;
  final String productId;
  final ProductCategory? category;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    var safe = 0;
    var attention = 0;
    var flagged = 0;

    for (final ingredient in ingredients) {
      switch (ingredient.classification) {
        case SafetyClassification.safe:
          safe++;
        case SafetyClassification.needsAttention:
          attention++;
        case SafetyClassification.flagged:
          flagged++;
        case SafetyClassification.unknown:
          attention++;
      }
    }

    final title = switch (category) {
      ProductCategory.food => 'Ingredients & Additives',
      ProductCategory.cosmetic => 'INCI Ingredients',
      _ => 'Ingredients',
    };

    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          Text(title, style: AppTypography.title),
          const SizedBox(height: AppSpacing.md),
          Wrap(
            spacing: AppSpacing.sm,
            runSpacing: AppSpacing.sm,
            children: <Widget>[
              _CountBadge(
                label: '$safe Safe',
                badge: StatusBadge(status: AppStatus.safe),
              ),
              _CountBadge(
                label: '$attention Needs attention',
                badge: StatusBadge(status: AppStatus.needsAttention),
              ),
              _CountBadge(
                label: '$flagged Flagged',
                badge: StatusBadge(status: AppStatus.flagged),
              ),
            ],
          ),
          if (ingredients.isEmpty) ...<Widget>[
            const SizedBox(height: AppSpacing.md),
            Text(
              'No ingredients were returned for this product.',
              style: AppTypography.bodySmall,
            ),
          ],
          const SizedBox(height: AppSpacing.lg),
          PrimaryButton(
            label: 'View all ingredients',
            icon: Icons.list_alt_outlined,
            onPressed: () =>
                context.push(AppRoutes.ingredientListPath(productId)),
          ),
        ],
      ),
    );
  }
}

class _CountBadge extends StatelessWidget {
  const _CountBadge({required this.label, required this.badge});

  final String label;
  final Widget badge;

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: <Widget>[
        Text(label, style: AppTypography.label),
        const SizedBox(width: AppSpacing.xs),
        badge,
      ],
    );
  }
}
