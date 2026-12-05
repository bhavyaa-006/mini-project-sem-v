import 'package:material_ui/material_ui.dart';

import '../../../../core/theme/app_colors.dart';
import '../../../../core/theme/app_radius.dart';
import '../../../../core/theme/app_spacing.dart';
import '../../../../core/theme/app_typography.dart';
import '../../../../shared/widgets/app_card.dart';
import '../../data/models/product.dart';
import '../../data/models/safety_models.dart';

class WhyScoreSection extends StatefulWidget {
  const WhyScoreSection({
    required this.explanation,
    this.category,
    super.key,
  });

  final ScoreExplanation explanation;
  final ProductCategory? category;

  @override
  State<WhyScoreSection> createState() => _WhyScoreSectionState();
}

class _WhyScoreSectionState extends State<WhyScoreSection> {
  bool _expanded = false;

  @override
  Widget build(BuildContext context) {
    final subtitle = switch (widget.category) {
      ProductCategory.cosmetic => 'Automated CDSCO & INCI formulation breakdown',
      ProductCategory.food => 'Automated FSSAI & nutrition breakdown',
      _ => 'Automated FSSAI / CDSCO & nutrition breakdown',
    };

    return AppCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: <Widget>[
          InkWell(
            onTap: () => setState(() => _expanded = !_expanded),
            child: Row(
              children: <Widget>[
                const Icon(Icons.insights_outlined, color: AppColors.primary),
                const SizedBox(width: AppSpacing.sm),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      Text('Why this score?', style: AppTypography.title),
                      Text(
                        subtitle,
                        style: AppTypography.bodySmall,
                      ),
                    ],
                  ),
                ),
                Icon(
                  _expanded
                      ? Icons.keyboard_arrow_up
                      : Icons.keyboard_arrow_down,
                ),
              ],
            ),
          ),
          AnimatedCrossFade(
            crossFadeState: _expanded
                ? CrossFadeState.showFirst
                : CrossFadeState.showSecond,
            duration: const Duration(milliseconds: 250),
            firstChild: Padding(
              padding: const EdgeInsets.only(top: AppSpacing.md),
              child: Container(
                width: double.infinity,
                padding: const EdgeInsets.all(AppSpacing.md),
                decoration: BoxDecoration(
                  color: AppColors.surfaceVariant,
                  borderRadius: BorderRadius.circular(AppRadius.md),
                ),
                child: Text(widget.explanation.why, style: AppTypography.body),
              ),
            ),
            secondChild: const SizedBox.shrink(),
          ),
        ],
      ),
    );
  }
}
