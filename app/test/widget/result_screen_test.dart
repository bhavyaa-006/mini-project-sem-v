import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:safescan_app/core/router/routes.dart';
import 'package:safescan_app/features/profile/providers/profile_provider.dart';
import 'package:safescan_app/features/result/data/models/product.dart';
import 'package:safescan_app/features/result/data/models/scan_result.dart';
import 'package:safescan_app/features/result/presentation/result_screen.dart';
import 'package:safescan_app/features/result/providers/result_provider.dart';
import '../support/test_doubles.dart';

void main() {
  testWidgets('unknown result shows a retryable unavailable state', (
    tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          analysisRepositoryProvider.overrideWithValue(
            FakeAnalysisRepository(),
          ),
        ],
        child: const MaterialApp(home: ResultScreen(id: 'unknown-result')),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('This product result is not available.'), findsOneWidget);
    expect(find.text('Try again'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('displays Matched via Web Search provenance badge with domains', (
    tester,
  ) async {
    final base = scanResultFixture(id: 'web-result-1');
    final webResult = ScanResult(
      id: base.id,
      product: const Product(
        id: 'product-web-1',
        barcode: '8904000000001',
        name: 'All Natural Peanut Butter',
        brand: 'Pintola',
        category: ProductCategory.food,
      ),
      timestamp: base.timestamp,
      overallSafetyScore: 75,
      safetyClassification: SafetyClassification.needsAttention,
      nutriScore: NutriScore.b,
      legalMetrology: base.legalMetrology,
      explanation: base.explanation,
      summary: 'Matched via open web sources.',
      source: 'web_search',
      sourceUrls: const <String>[
        'https://www.pintola.in/products/classic-peanut-butter',
      ],
    );

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          analysisRepositoryProvider.overrideWithValue(
            FakeAnalysisRepository(
              results: <String, ScanResult>{webResult.id: webResult},
            ),
          ),
          profileRepositoryProvider.overrideWithValue(FakeProfileRepository()),
        ],
        child: MaterialApp(
          home: ResultScreen(id: webResult.id, initialResult: webResult),
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(
      find.text('Unverified, from web sources (pintola.in)'),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
  });

  test(
    'labelScannerPath encodes optional cosmetic category query parameter',
    () {
      expect(AppRoutes.labelScannerPath(), AppRoutes.labelScanner);
      expect(
        AppRoutes.labelScannerPath(category: 'cosmetics'),
        '${AppRoutes.labelScanner}?category=cosmetics',
      );
    },
  );
}
