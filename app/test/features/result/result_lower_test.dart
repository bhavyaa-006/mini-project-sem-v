import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';
import 'package:safescan_app/features/result/data/models/product.dart';
import 'package:safescan_app/features/result/data/models/safety_models.dart';
import 'package:safescan_app/features/result/presentation/widgets/ingredient_summary_card.dart';
import 'package:safescan_app/features/result/presentation/widgets/legal_metrology_card.dart';
import 'package:safescan_app/features/result/presentation/widgets/verified_uncertain_section.dart';
import 'package:safescan_app/features/result/presentation/widgets/why_score_section.dart';
import '../../support/test_doubles.dart';

void main() {
  testWidgets('compliant legal card renders overall compliant status', (
    tester,
  ) async {
    final result = scanResultFixture();

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: LegalMetrologyCard(legal: result.legalMetrology),
          ),
        ),
      ),
    );

    expect(find.text('Legal Metrology'), findsOneWidget);
    expect(find.text('Compliant'), findsWidgets);
  });

  testWidgets('legal card exposes data-side verification action', (
    tester,
  ) async {
    var tapped = false;
    final result = scanResultFixture();

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: LegalMetrologyCard(
              legal: result.legalMetrology,
              onUpload: () => tapped = true,
            ),
          ),
        ),
      ),
    );

    expect(find.text('Upload All Sides With Data to Verify'), findsOneWidget);
    expect(
      find.text(
        'Select 1–4 photos covering ingredients, nutrition table, and MRP/expiry panels',
      ),
      findsOneWidget,
    );
    await tester.tap(find.text('Upload All Sides With Data to Verify'));
    expect(tapped, isTrue);
  });

  testWidgets('legal card expands the extracted OCR text', (tester) async {
    final result = scanResultFixture(
      legalMetrology: const LegalMetrologyInfo(
        mrp: null,
        netQuantity: null,
        manufacturer: null,
        expiryDate: null,
        mandatoryDeclarations: <String>[],
        fieldStatuses: <String, LegalFieldStatus>{},
        rawOcrText: 'MRP Rs 95.00\nB.NO AB123',
      ),
    );

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: LegalMetrologyCard(legal: result.legalMetrology),
          ),
        ),
      ),
    );

    expect(find.text('View extracted OCR text'), findsOneWidget);
    await tester.ensureVisible(find.text('View extracted OCR text'));
    await tester.tap(find.text('View extracted OCR text'));
    await tester.pumpAndSettle();
    expect(find.text('MRP Rs 95.00\nB.NO AB123'), findsOneWidget);
  });

  testWidgets('unverified legal fields can be manually confirmed', (
    tester,
  ) async {
    String? confirmedField;
    String? confirmedValue;
    final result = scanResultFixture(
      legalMetrology: const LegalMetrologyInfo(
        mrp: 'MRP Rs. 95.00',
        netQuantity: null,
        manufacturer: null,
        expiryDate: null,
        mandatoryDeclarations: <String>[],
        fieldStatuses: <String, LegalFieldStatus>{
          'MRP': LegalFieldStatus.compliant,
          'Expiry date': LegalFieldStatus.compliant,
          'Batch number': LegalFieldStatus.unableToVerify,
        },
        checks: <LegalMetrologyCheck>[
          LegalMetrologyCheck(
            clauseId: '6(1)(e)',
            title: 'Maximum Retail Price',
            status: 'PASS',
            field: 'mrp',
            extractedValue: 'MRP Rs. 95.00',
            source: 'ocr',
          ),
          LegalMetrologyCheck(
            clauseId: '6(1)(da)',
            title: 'Expiry date',
            status: 'PASS',
            field: 'expiry_date',
            extractedValue: '10/2026',
            source: 'ocr_ai',
          ),
        ],
      ),
    );

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: LegalMetrologyCard(
              legal: result.legalMetrology,
              onConfirmField: (field, value) async {
                confirmedField = field;
                confirmedValue = value;
                return true;
              },
            ),
          ),
        ),
      ),
    );

    expect(find.text('OCR verified'), findsNWidgets(2));
    expect(find.text('Enter manually'), findsWidgets);

    await tester.ensureVisible(find.text('Batch number'));
    await tester.tap(find.text('Batch number'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'AB-123');
    await tester.tap(find.text('Confirm'));
    await tester.pumpAndSettle();

    expect(confirmedField, 'batch_number');
    expect(confirmedValue, 'AB-123');
  });

  testWidgets('manually confirmed field shows Manually entered badge', (
    tester,
  ) async {
    final result = scanResultFixture(
      legalMetrology: const LegalMetrologyInfo(
        mrp: null,
        netQuantity: null,
        manufacturer: null,
        expiryDate: null,
        batchNumber: 'AB-123',
        mandatoryDeclarations: <String>[],
        fieldStatuses: <String, LegalFieldStatus>{
          'Batch number': LegalFieldStatus.compliant,
        },
        checks: <LegalMetrologyCheck>[
          LegalMetrologyCheck(
            clauseId: 'manual.batch_number',
            title: 'Batch number',
            status: 'pass',
            field: 'batch_number',
            extractedValue: 'AB-123',
            source: 'user_confirmed',
          ),
        ],
      ),
    );

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: LegalMetrologyCard(legal: result.legalMetrology),
          ),
        ),
      ),
    );

    expect(find.text('Manually entered'), findsOneWidget);
    expect(find.text('OCR verified'), findsNothing);
  });

  testWidgets('missing legal card renders missing and unavailable values', (
    tester,
  ) async {
    final result = scanResultFixture(
      legalMetrology: const LegalMetrologyInfo(
        mrp: null,
        netQuantity: null,
        manufacturer: null,
        expiryDate: null,
        mandatoryDeclarations: <String>['MRP', 'Net quantity'],
        fieldStatuses: <String, LegalFieldStatus>{
          'MRP': LegalFieldStatus.missing,
          'Net quantity': LegalFieldStatus.missing,
        },
      ),
    );

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: LegalMetrologyCard(legal: result.legalMetrology),
          ),
        ),
      ),
    );

    expect(find.text('Information missing'), findsWidgets);
    expect(find.text('Information missing'), findsWidgets);
  });

  testWidgets('barcode-only legal card prompts for the label photo', (
    tester,
  ) async {
    final result = scanResultFixture(
      legalMetrology: const LegalMetrologyInfo(
        mrp: null,
        netQuantity: null,
        manufacturer: null,
        expiryDate: null,
        mandatoryDeclarations: <String>['MRP', 'Net quantity'],
        fieldStatuses: <String, LegalFieldStatus>{
          'MRP': LegalFieldStatus.missing,
          'Net quantity': LegalFieldStatus.missing,
        },
      ),
    );

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: LegalMetrologyCard(
              legal: result.legalMetrology,
              barcodeOnly: true,
            ),
          ),
        ),
      ),
    );

    expect(
      find.text('Not in barcode database — scan back label'),
      findsWidgets,
    );
    expect(find.text('Information missing'), findsNothing);
    expect(find.text('Unable to verify'), findsWidgets);
  });

  testWidgets('non-compliant legal card renders non-compliant status', (
    tester,
  ) async {
    final result = scanResultFixture(
      legalMetrology: const LegalMetrologyInfo(
        mrp: 'Invalid declaration',
        netQuantity: null,
        manufacturer: null,
        expiryDate: null,
        mandatoryDeclarations: <String>['MRP'],
        fieldStatuses: <String, LegalFieldStatus>{
          'MRP': LegalFieldStatus.nonCompliant,
        },
      ),
    );

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: LegalMetrologyCard(legal: result.legalMetrology),
          ),
        ),
      ),
    );

    expect(find.text('Non-compliant'), findsWidgets);
  });

  testWidgets('why, verified and ingredient sections render', (tester) async {
    final result = scanResultFixture(
      id: 'cosmetic',
      category: ProductCategory.cosmetic,
    );

    await tester.pumpWidget(
      ProviderScope(
        child: MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: Column(
                children: <Widget>[
                  WhyScoreSection(explanation: result.explanation),
                  VerifiedUncertainSection(explanation: result.explanation),
                  IngredientSummaryCard(
                    ingredients: result.ingredients,
                    productId: result.id,
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );

    expect(find.text('Why this score?'), findsOneWidget);
    expect(find.text('Verified vs uncertain'), findsOneWidget);
    expect(find.text('View all ingredients'), findsOneWidget);
  });
}
