import 'dart:io';

import 'package:dio/dio.dart';
import 'package:path_provider/path_provider.dart';

import '../../../core/constants/api_endpoints.dart';
import '../../../core/network/api_exception.dart';

abstract interface class ReportRepository {
  Future<File> downloadPdf(String scanId);
}

class MockReportRepository implements ReportRepository {
  const MockReportRepository({this.delay = const Duration(milliseconds: 900)});

  final Duration delay;

  @override
  Future<File> downloadPdf(String scanId) async {
    await Future<void>.delayed(delay);

    final directory = await getApplicationDocumentsDirectory();
    final file = File('${directory.path}/SAMPLE_SafeScan_Report_$scanId.txt');

    await file.writeAsString(
      'SAFE-SCAN / PACK-CHECK AI\n'
      'SAMPLE PLACEHOLDER REPORT — NOT A REAL PDF\n'
      'Scan ID: $scanId\n\n'
      'Report sections:\n'
      '- Product details\n'
      '- Safety and Nutri-Score / cosmetic score\n'
      '- Legal Metrology compliance\n'
      '- Ingredient analysis\n'
      '- Allergy and skin warnings\n'
      '- Verified vs uncertain information\n\n'
      'Informational mock data only. Not medical advice.\n',
      flush: true,
    );

    return file;
  }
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
