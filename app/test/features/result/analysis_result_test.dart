import 'package:flutter_test/flutter_test.dart';
import 'package:safescan_app/features/history/data/models/history_item.dart';
import 'package:safescan_app/features/result/data/models/scan_result.dart';
import 'package:safescan_app/features/result/data/models/product.dart';
import '../../support/test_doubles.dart';

void main() {
  group('Analysis response mapping', () {
    test('maps food and cosmetic product categories', () {
      final food = scanResultFixture(id: 'food');
      final cosmetic = scanResultFixture(
        id: 'cosmetic',
        category: ProductCategory.cosmetic,
      );

      expect(food.product.category, ProductCategory.food);
      expect(cosmetic.product.category, ProductCategory.cosmetic);
    });

    test(
      'returns no result for an identifier absent from the source',
      () async {
        final result = await FakeAnalysisRepository(
          results: <String, ScanResult>{},
        ).getResult('not-a-result');

        expect(result, isNull);
      },
    );

    test('preserves unidentified OCR data as unavailable', () {
      final result = ScanResult.fromJson(<String, dynamic>{
        'scan_id': 'ocr-1',
        'name': null,
        'brand': null,
        'category': null,
        'score': null,
        'ingredients_list': <String>['Water', 'Citric acid'],
        'summary': 'Only extracted label declarations are available.',
        'legal_metrology': <String, dynamic>{},
      });
      final history = HistoryItem.fromJson(<String, dynamic>{
        'id': 'ocr-1',
        'product_name': null,
        'category': null,
        'score': null,
        'timestamp': '2025-01-01T00:00:00Z',
      });

      expect(result.product.category, ProductCategory.unknown);
      expect(result.overallSafetyScore, isNull);
      expect(result.scoreBand, SafetyClassification.unknown);
      expect(
        result.ingredients.map((ingredient) => ingredient.classification),
        everyElement(SafetyClassification.unknown),
      );
      expect(history.product.category, ProductCategory.unknown);
      expect(history.safetyScore, isNull);
      expect(history.classification, SafetyClassification.unknown);
    });
  });
}
