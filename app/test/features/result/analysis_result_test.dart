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

    test(
      'maps nullable scores, tri-state compliance, candidates, and web provenance',
      () {
        final result = ScanResult.fromJson(<String, dynamic>{
          'scan_id': 'name-1',
          'name': 'Oat Drink',
          'score': null,
          'score_status': 'insufficient_data',
          'score_reason': 'Nutrition is missing.',
          'missing_score_fields': <String>['sugars_g'],
          'resolution_status': 'ambiguous',
          'candidates': <Map<String, dynamic>>[
            <String, dynamic>{
              'name': 'Oat Drink Original',
              'brand': 'Acme',
              'source_url': 'https://example.test/product',
            },
          ],
          'is_unverified_web_result': true,
          'listed_price': '₹120',
          'sources': <String>['https://example.test/product'],
          'legal_metrology': <String, dynamic>{
            'overall_status': 'insufficient_data',
            'compliant': false,
            'missing_required_fields': <String>['MRP'],
            'failed_fields': <String>[],
            'product_expired': true,
            'expiry_warning': 'Past best-before date.',
          },
        });

        expect(result.overallSafetyScore, isNull);
        expect(result.scoreStatus, 'insufficient_data');
        expect(result.missingScoreFields, <String>['sugars_g']);
        expect(result.resolutionStatus, 'ambiguous');
        expect(result.candidates.single.name, 'Oat Drink Original');
        expect(result.isUnverifiedWebResult, isTrue);
        expect(result.listedPrice, '₹120');
        expect(result.legalMetrology.status.name, 'insufficientData');
        expect(result.legalMetrology.productExpired, isTrue);
      },
    );

    test(
      'maps all FastAPI legal_metrology snake_case fields and clause_checks',
      () {
        final result = ScanResult.fromJson(<String, dynamic>{
          'scan_id': 'scan-lm-1',
          'name': 'Masala Oats',
          'brand': 'Acme Foods',
          'category': 'food',
          'score': 78,
          'summary': 'Parsed label.',
          'legal_metrology': <String, dynamic>{
            'compliant': true,
            'mrp': '₹95.00',
            'net_quantity': '200 g',
            'manufacture_date': '04/2026',
            'expiry_date': '10/2027',
            'batch_number': 'AB12-3',
            'manufacturer_name': 'Acme Foods Pvt Ltd',
            'manufacturer_address': 'Bengaluru - 560064',
            'consumer_care_details': '1800-123-4567',
            'country_of_origin': 'India',
            'fssai_license_number': '10012021000071',
            'raw_ocr_text': 'MRP Rs 95.00',
            'checks': <Map<String, dynamic>>[],
            'clause_checks': <Map<String, dynamic>>[
              <String, dynamic>{
                'clause_id': '6(1)(e)',
                'title': 'Maximum Retail Price',
                'status': 'PASS',
                'field': 'mrp',
                'extracted_value': '₹95.00',
                'source': 'ocr_ai',
              },
            ],
          },
        });

        final legal = result.legalMetrology;
        expect(legal.compliant, isTrue);
        expect(legal.mrp, '₹95.00');
        expect(legal.netQuantity, '200 g');
        expect(legal.manufactureDate, '04/2026');
        expect(legal.expiryDate, '10/2027');
        expect(legal.batchNumber, 'AB12-3');
        expect(legal.manufacturer, 'Acme Foods Pvt Ltd');
        expect(legal.manufacturerAddress, 'Bengaluru - 560064');
        expect(legal.consumerCareDetails, '1800-123-4567');
        expect(legal.countryOfOrigin, 'India');
        expect(legal.fssaiLicenseNumber, '10012021000071');
        expect(legal.rawOcrText, 'MRP Rs 95.00');
        expect(legal.checks, hasLength(1));
        expect(legal.checks.first.source, 'ocr_ai');
      },
    );

    test(
      'maps top-level product_name, ingredients, nutrition_per_100g and nested fallback keys cleanly',
      () {
        final topLevel = ScanResult.fromJson(<String, dynamic>{
          'scan_id': 'top-1',
          'product_name': 'Classic Peanut Butter',
          'name': 'Unknown Product',
          'brand': 'Pintola',
          'product_type': 'food',
          'ingredients': <String>['Roasted Peanuts'],
          'nutrition_per_100g': <String, dynamic>{'energy_kcal': 625.0},
          'legal_metrology': null,
        });
        expect(topLevel.product.name, 'Classic Peanut Butter');
        expect(topLevel.product.brand, 'Pintola');
        expect(topLevel.product.category, ProductCategory.food);
        expect(topLevel.ingredients.map((e) => e.name), <String>['Roasted Peanuts']);
        expect(topLevel.nutritionFacts['energy_kcal'], 625.0);

        final nested = ScanResult.fromJson(<String, dynamic>{
          'scan_id': 'nested-1',
          'name': null,
          'product': <String, dynamic>{
            'product_name': 'Herbal Shampoo',
            'brand': 'Himalaya',
            'product_type': 'cosmetics',
          },
          'extraction': <String, dynamic>{
            'ingredients': <String, dynamic>{
              'value': <String>['Aqua', 'Sodium Laureth Sulfate'],
            },
          },
        });
        expect(nested.product.name, 'Herbal Shampoo');
        expect(nested.product.brand, 'Himalaya');
        expect(nested.product.category, ProductCategory.cosmetic);
        expect(
          nested.ingredients.map((e) => e.name),
          <String>['Aqua', 'Sodium Laureth Sulfate'],
        );
      },
    );
  });
}
