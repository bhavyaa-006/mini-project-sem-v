import 'dart:io';

import 'package:dio/dio.dart';
import 'package:path_provider/path_provider.dart';

import '../../../core/constants/api_endpoints.dart';
import '../../../core/network/api_exception.dart';

abstract interface class ReportRepository {
  Future<File> downloadPdf(String scanId);
}

class RealReportRepository implements ReportRepository {
  const RealReportRepository(this._dio);

  final Dio _dio;

  @override
  Future<File> downloadPdf(String scanId) => apiCall(() async {
    final response = await _dio.get<List<int>>(
      ApiEndpoints.report(scanId),
      options: Options(responseType: ResponseType.bytes),
    );
    final bytes = response.data;
    if (bytes == null || bytes.isEmpty) {
      throw const ApiException(
        message: 'The server returned an empty PDF report.',
        code: 'empty_report',
      );
    }
    final directory = await getTemporaryDirectory();
    final file = File('${directory.path}/SafeScan_Report_$scanId.pdf');
    await file.writeAsBytes(bytes, flush: true);
    return file;
  });
}
