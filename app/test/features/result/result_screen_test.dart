import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:safescan_app/features/profile/providers/profile_provider.dart';
import 'package:safescan_app/features/result/data/models/product.dart';
import 'package:safescan_app/features/result/data/models/scan_result.dart';
import 'package:safescan_app/features/result/presentation/result_screen.dart';
import 'package:safescan_app/features/result/providers/result_provider.dart';
import '../../support/test_doubles.dart';
import 'package:safescan_app/shared/widgets/nutri_score_badge.dart';
import 'package:safescan_app/shared/widgets/score_ring.dart';

void main() {
  testWidgets('Food result shows Nutri-Score and not cosmetic score', (
    tester,
  ) async {
    final result = scanResultFixture(id: 'food-result');
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          analysisRepositoryProvider.overrideWithValue(
            FakeAnalysisRepository(
              results: <String, ScanResult>{result.id: result},
            ),
          ),
          profileRepositoryProvider.overrideWithValue(FakeProfileRepository()),
        ],
        child: const MaterialApp(home: ResultScreen(id: 'food-result')),
      ),
    );

    await tester.pumpAndSettle();

    expect(find.text('Nutri-Score'), findsOneWidget);
    expect(find.byType(NutriScoreBadge), findsOneWidget);
    expect(find.text('Cosmetic Safety Score'), findsNothing);
  });

  testWidgets(
    'Cosmetic result shows Cosmetic Safety Score and not Nutri-Score',
    (tester) async {
      final result = scanResultFixture(
        id: 'cosmetic-result',
        category: ProductCategory.cosmetic,
      );
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            analysisRepositoryProvider.overrideWithValue(
              FakeAnalysisRepository(
                results: <String, ScanResult>{result.id: result},
              ),
            ),
            profileRepositoryProvider.overrideWithValue(
              FakeProfileRepository(),
            ),
          ],
          child: const MaterialApp(home: ResultScreen(id: 'cosmetic-result')),
        ),
      );

      await tester.pumpAndSettle();

      expect(find.text('Cosmetic Safety Score'), findsOneWidget);
      expect(find.byType(ScoreRing), findsWidgets);
      expect(find.text('Nutri-Score'), findsNothing);
    },
  );

  testWidgets('Long product name stays in a scrollable layout', (tester) async {
    final result = scanResultFixture(
      id: 'long-result',
      name: 'A very long product name that needs safe wrapping',
    );
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          analysisRepositoryProvider.overrideWithValue(
            FakeAnalysisRepository(
              results: <String, ScanResult>{result.id: result},
            ),
          ),
          profileRepositoryProvider.overrideWithValue(FakeProfileRepository()),
        ],
        child: const MaterialApp(home: ResultScreen(id: 'long-result')),
      ),
    );

    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  });
}
