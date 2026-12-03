import 'package:dio/dio.dart';

import '../../../core/constants/api_endpoints.dart';
import '../../../core/network/api_exception.dart';
import '../../result/data/models/product.dart';
import 'models/history_item.dart';

abstract interface class HistoryRepository {
  Future<List<HistoryItem>> getHistory();
  Future<void> addHistoryItem(HistoryItem item);
  Future<void> deleteHistoryItem(String id);
  Future<void> clearHistory();
}

class MockHistoryRepository implements HistoryRepository {
  const MockHistoryRepository({this.delay = const Duration(milliseconds: 400)});

  final Duration delay;

  static final List<HistoryItem> _items = <HistoryItem>[
    HistoryItem(
      id: 'mock-history-1',
      resultId: 'mock-food-good',
      product: const Product(
        barcode: '890100100001',
        name: 'MOCK Wholegrain Breakfast Oats',
        brand: 'Mock Harvest',
        category: ProductCategory.food,
      ),
      safetyScore: 92,
      classification: SafetyClassification.safe,
      scannedAt: DateTime(2026, 11, 20, 10, 30),
    ),
    HistoryItem(
      id: 'mock-history-2',
      resultId: 'mock-cosmetic-flagged',
      product: const Product(
        barcode: '890100100004',
        name: 'MOCK Strong Perfume Cream',
        brand: 'Mock Beauty',
        category: ProductCategory.cosmetic,
      ),
      safetyScore: 42,
      classification: SafetyClassification.flagged,
      scannedAt: DateTime(2026, 11, 19, 18, 10),
    ),
    HistoryItem(
      id: 'mock-history-3',
      resultId: 'mock-cosmetic-good',
      product: const Product(
        barcode: '890100100003',
        name: 'MOCK Gentle Face Moisturiser',
        brand: 'Mock SkinCare',
        category: ProductCategory.cosmetic,
      ),
      safetyScore: 88,
      classification: SafetyClassification.safe,
      scannedAt: DateTime(2026, 11, 18, 9, 15),
    ),
  ];

  @override
  Future<List<HistoryItem>> getHistory() async {
    await Future<void>.delayed(delay);
    return List<HistoryItem>.unmodifiable(_items);
  }

  @override
  Future<void> addHistoryItem(HistoryItem item) async {
    await Future<void>.delayed(delay);
    _items.insert(0, item);
  }

  @override
  Future<void> deleteHistoryItem(String id) async {
    await Future<void>.delayed(delay);
    _items.removeWhere((item) => item.id == id);
  }

  @override
  Future<void> clearHistory() async {
    await Future<void>.delayed(delay);
    _items.clear();
  }
}

class RealHistoryRepository implements HistoryRepository {
  const RealHistoryRepository(this._dio);

  final Dio _dio;

  @override
  Future<List<HistoryItem>> getHistory() => apiCall(() async {
    final response = await _dio.get<Map<String, dynamic>>(ApiEndpoints.history);
    final items = response.data?['items'];
    if (items is! List) {
      throw const ApiException(
        message: 'The server returned an invalid scan history.',
        code: 'invalid_response',
      );
    }
    return items
        .whereType<Map>()
        .map(
          (item) => HistoryItem.fromJson(
            item.map((key, value) => MapEntry(key.toString(), value)),
          ),
        )
        .toList();
  });

  @override
  Future<void> addHistoryItem(HistoryItem item) => Future<void>.error(
    UnsupportedError('Scans are saved by the analysis endpoints.'),
  );

  @override
  Future<void> deleteHistoryItem(String id) => apiCall(() async {
    await _dio.delete<void>(ApiEndpoints.historyItem(id));
  });

  @override
  Future<void> clearHistory() => apiCall(() async {
    await _dio.delete<void>(ApiEndpoints.history);
  });
}
