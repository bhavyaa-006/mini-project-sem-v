import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:safescan_app/features/result/providers/result_provider.dart';
import 'package:safescan_app/features/result/data/models/scan_result.dart';
import 'package:safescan_app/features/scan/providers/scan_provider.dart';
import '../../support/test_doubles.dart';

void main() {
  test('barcode flow opens an analysis result', () async {
    final result = scanResultFixture();
    final container = ProviderContainer(
      overrides: [
        productLookupRepositoryProvider.overrideWithValue(
          FakeProductLookupRepository(result: result),
        ),
        analysisRepositoryProvider.overrideWithValue(
          FakeAnalysisRepository(
            results: <String, ScanResult>{result.id: result},
          ),
        ),
      ],
    );
    addTearDown(container.dispose);

    await container
        .read(scanProcessingProvider.notifier)
        .processBarcode(result.product.barcode);

    expect(
      container.read(scanProcessingProvider).status,
      ProcessingStatus.success,
    );
    expect(container.read(scanProcessingProvider).result?.id, result.id);
  });

  test('unknown barcode flow ends as not found', () async {
    final container = ProviderContainer(
      overrides: [
        productLookupRepositoryProvider.overrideWithValue(
          FakeProductLookupRepository(),
        ),
      ],
    );
    addTearDown(container.dispose);

    await container
        .read(scanProcessingProvider.notifier)
        .processBarcode('unknown-barcode');

    expect(
      container.read(scanProcessingProvider).status,
      ProcessingStatus.notFound,
    );
  });

  test('cancel prevents a stale processing success', () async {
    final result = scanResultFixture();
    final container = ProviderContainer(
      overrides: [
        productLookupRepositoryProvider.overrideWithValue(
          FakeProductLookupRepository(
            result: result,
            delay: const Duration(milliseconds: 100),
          ),
        ),
      ],
    );
    addTearDown(container.dispose);

    final future = container
        .read(scanProcessingProvider.notifier)
        .processBarcode(result.product.barcode);
    container.read(scanProcessingProvider.notifier).cancel();
    await future;

    expect(
      container.read(scanProcessingProvider).status,
      ProcessingStatus.cancelled,
    );
  });
}
