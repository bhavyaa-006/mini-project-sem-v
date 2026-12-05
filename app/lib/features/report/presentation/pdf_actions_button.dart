import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:share_plus/share_plus.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/theme/app_sizing.dart';
import '../../../core/theme/app_spacing.dart';
import '../providers/report_provider.dart';

class PdfActionsButton extends ConsumerWidget {
  const PdfActionsButton({required this.scanId, super.key});

  final String scanId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final rawState = ref.watch(reportProvider);
    final state = rawState.scanId == scanId ? rawState : const ReportState();

    if (state.status == ReportStatus.success && state.file != null) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          SizedBox(
            height: AppSizing.buttonHeight,
            child: ElevatedButton.icon(
              onPressed: () async {
                try {
                  await SharePlus.instance.share(
                    ShareParams(
                      files: <XFile>[XFile(state.file!.path)],
                      text: 'SafeScan product report',
                    ),
                  );
                } catch (_) {
                  ScaffoldMessenger.of(context).showSnackBar(
                    const SnackBar(
                      content: Text('The share sheet could not be opened.'),
                    ),
                  );
                }
              },
              icon: const Icon(Icons.share_outlined),
              label: const Text('Share report'),
            ),
          ),
          const SizedBox(height: AppSpacing.sm),
          OutlinedButton.icon(
            onPressed: () {
              ScaffoldMessenger.of(context).showSnackBar(
                SnackBar(content: Text('Report saved at ${state.file!.path}')),
              );
            },
            icon: const Icon(Icons.download_outlined),
            label: const Text('Report downloaded'),
          ),
        ],
      );
    }

    return SizedBox(
      height: AppSizing.buttonHeight,
      child: ElevatedButton.icon(
        onPressed: state.status == ReportStatus.generating
            ? null
            : () => ref.read(reportProvider.notifier).generate(scanId),
        icon: state.status == ReportStatus.generating
            ? const SizedBox.square(
                dimension: AppSizing.iconSm,
                child: CircularProgressIndicator(strokeWidth: 2),
              )
            : const Icon(Icons.description_outlined),
        label: Text(
          state.status == ReportStatus.generating
              ? 'Downloading...'
              : 'Download PDF report',
        ),
      ),
    );
  }
}
