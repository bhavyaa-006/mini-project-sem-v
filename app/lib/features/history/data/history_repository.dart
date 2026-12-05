import 'package:dio/dio.dart';

import '../../../core/constants/api_endpoints.dart';
import '../../../core/network/api_exception.dart';
import 'models/history_item.dart';

abstract interface class HistoryRepository {
  Future<List<HistoryItem>> getHistory();
  Future<void> addHistoryItem(HistoryItem item);
  Future<void> deleteHistoryItem(String id);
  Future<void> clearHistory();
}

class RealHistoryRepository implements HistoryRepository {
  const RealHistoryRepository(this._dio);

  final Dio _dio;

  @override
  Future<List<HistoryItem>> getHistory() => apiCall(() async {
    final response = await _dio.get<Object?>(ApiEndpoints.history);
    final Object? payload = response.data;
    final Object? entries = switch (payload) {
      List<dynamic> list => list,
      Map<dynamic, dynamic> map => map['items'],
      _ => null,
    };
    if (entries is! List) {
      throw const ApiException(
        message: 'The server returned an invalid scan-history response.',
        code: 'invalid_response',
      );
    }
    return entries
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
