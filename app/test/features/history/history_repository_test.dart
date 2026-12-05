import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:safescan_app/features/history/data/history_repository.dart';

void main() {
  test('history parses the API list and preserves scan IDs', () async {
    final dio = Dio(BaseOptions(baseUrl: 'https://test.local'));
    dio.httpClientAdapter = _HistoryAdapter(<Map<String, Object>>[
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
    ]);
    addTearDown(dio.close);

    final history = await RealHistoryRepository(dio).getHistory();

    expect(history, hasLength(1));
    expect(history.single.id, 'scan-123');
    expect(history.single.resultId, 'scan-123');
    expect(history.single.product.id, 'product-456');
    expect(history.single.product.name, 'Test product');
  });

  test('history accepts an empty list in the backend items envelope', () async {
    final dio = Dio(BaseOptions(baseUrl: 'https://test.local'));
    dio.httpClientAdapter = _HistoryAdapter(<String, Object>{
      'items': <Object>[],
      'total': 0,
    });
    addTearDown(dio.close);

    final history = await RealHistoryRepository(dio).getHistory();

    expect(history, isEmpty);
  });

  test('history accepts an empty list response for new accounts', () async {
    final dio = Dio(BaseOptions(baseUrl: 'https://test.local'));
    dio.httpClientAdapter = _HistoryAdapter(<Object>[]);
    addTearDown(dio.close);

    final history = await RealHistoryRepository(dio).getHistory();

    expect(history, isEmpty);
  });
}

class _HistoryAdapter implements HttpClientAdapter {
  _HistoryAdapter(this.payload);

  final Object payload;

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    return ResponseBody.fromString(
      jsonEncode(payload),
      200,
      headers: <String, List<String>>{
        Headers.contentTypeHeader: <String>[Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}
