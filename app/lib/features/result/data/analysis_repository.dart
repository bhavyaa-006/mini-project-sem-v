import 'package:dio/dio.dart';

import '../../../core/constants/api_endpoints.dart';
import '../../../core/network/api_exception.dart';
import '../data/models/scan_result.dart';

abstract interface class AnalysisRepository {
  Future<ScanResult?> getResult(String id);
  Future<ScanResult> confirmLegalMetrologyField({
    required String scanId,
    required String field,
    required String value,
  });
}

class RealAnalysisRepository implements AnalysisRepository {
  const RealAnalysisRepository(this._dio);

  final Dio _dio;

  @override
  Future<ScanResult?> getResult(String id) => apiCall(() async {
    final response = await _dio.get<Map<String, dynamic>>(
      ApiEndpoints.result(id),
    );
    final data = response.data;
    return data == null ? null : ScanResult.fromJson(data);
  });

  @override
  Future<ScanResult> confirmLegalMetrologyField({
    required String scanId,
    required String field,
    required String value,
  }) => apiCall(() async {
    final response = await _dio.patch<Map<String, dynamic>>(
      ApiEndpoints.legalMetrologyConfirmation(scanId),
      data: <String, String>{'field': field, 'value': value},
    );
    return ScanResult.fromJson(response.data ?? <String, dynamic>{});
  });
}
