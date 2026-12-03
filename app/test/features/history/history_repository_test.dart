import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:safescan_app/features/history/data/history_repository.dart';

void main() {
  test(
    'history reads the scan items envelope and preserves scan IDs',
    () async {
      final dio = Dio(BaseOptions(baseUrl: 'https://test.local'));
      dio.httpClientAdapter = _HistoryAdapter();
      addTearDown(dio.close);

      final history = await RealHistoryRepository(dio).getHistory();

      expect(history, hasLength(1));
      expect(history.single.id, 'scan-123');
      expect(history.single.resultId, 'scan-123');
      expect(history.single.product.id, 'product-456');
      expect(history.single.product.name, 'Test product');
    },
  );
}

class _HistoryAdapter implements HttpClientAdapter {
  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    return ResponseBody.fromString(
      jsonEncode(<String, Object>{
        'items': <Map<String, Object>>[
          <String, Object>{
            'id': 'scan-123',
            'product_id': 'product-456',
            'product_name': 'Test product',
            'brand': 'Test brand',
            'category': 'food',
            'score': 85,
            'rating_tier': 'excellent',
            'rating_label': 'Excellent',
            'is_compliant': true,
            'flagged_count': 0,
            'timestamp': '2025-01-02T03:04:05Z',
          },
        ],
        'total': 1,
      }),
      200,
      headers: <String, List<String>>{
        Headers.contentTypeHeader: <String>[Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}
