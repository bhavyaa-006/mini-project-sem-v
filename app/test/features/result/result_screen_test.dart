import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:safescan_app/features/profile/providers/profile_provider.dart';
import 'package:safescan_app/features/result/data/models/product.dart';
import 'package:safescan_app/features/result/data/models/safety_models.dart';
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

  testWidgets('ResultScreen updates legal metrology in place when confirmed', (
    tester,
  ) async {
    final initial = scanResultFixture(
      id: 'in-place-result',
      legalMetrology: const LegalMetrologyInfo(
        mrp: null,
        netQuantity: null,
        manufacturer: null,
        expiryDate: null,
        mandatoryDeclarations: <String>['Batch number'],
        fieldStatuses: <String, LegalFieldStatus>{
          'Batch number': LegalFieldStatus.unableToVerify,
        },
      ),
    );
    final updated = scanResultFixture(
      id: 'in-place-result',
      legalMetrology: const LegalMetrologyInfo(
        mrp: null,
        netQuantity: null,
        manufacturer: null,
        expiryDate: null,
        batchNumber: 'AB-999',
        mandatoryDeclarations: <String>['Batch number'],
        fieldStatuses: <String, LegalFieldStatus>{
          'Batch number': LegalFieldStatus.compliant,
        },
        checks: <LegalMetrologyCheck>[
          LegalMetrologyCheck(
            clauseId: 'manual.batch_number',
            title: 'Batch number',
            status: 'pass',
            field: 'batch_number',
            extractedValue: 'AB-999',
            source: 'user_confirmed',
          ),
        ],
      ),
    );
    final repo = _UpdatingAnalysisRepository(initial: initial, updated: updated);

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          analysisRepositoryProvider.overrideWithValue(repo),
          profileRepositoryProvider.overrideWithValue(FakeProfileRepository()),
        ],
        child: const MaterialApp(home: ResultScreen(id: 'in-place-result')),
      ),
    );
    await tester.pumpAndSettle();

    await tester.scrollUntilVisible(
      find.text('Batch number').first,
      300,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('Batch number').first);
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'AB-999');
    await tester.tap(find.text('Confirm'));
    await tester.pumpAndSettle();

    expect(find.text('AB-999'), findsWidgets);
    expect(find.text('Manually entered'), findsOneWidget);
  });
}

class _UpdatingAnalysisRepository extends FakeAnalysisRepository {
  _UpdatingAnalysisRepository({
    required ScanResult initial,
    required this.updated,
  }) : super(results: <String, ScanResult>{initial.id: initial});

  final ScanResult updated;

  @override
  Future<ScanResult> confirmLegalMetrologyField({
    required String scanId,
    required String field,
    required String value,
  }) async {
    results[scanId] = updated;
    return updated;
  }
}
