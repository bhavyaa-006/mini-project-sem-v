import 'dart:io';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/network/api_exception.dart';
import '../../../core/network/dio_client.dart';
import '../data/report_repository.dart';

enum ReportStatus { idle, generating, success, error }

class ReportState {
  const ReportState({
    this.status = ReportStatus.idle,
    this.scanId,
    this.file,
    this.message,
  });

  final ReportStatus status;
  final String? scanId;
  final File? file;
  final String? message;
}

class ReportNotifier extends Notifier<ReportState> {
  @override
  ReportState build() => const ReportState();

  ReportRepository get _repository => ref.read(reportRepositoryProvider);

  Future<void> generate(String scanId) async {
    state = ReportState(status: ReportStatus.generating, scanId: scanId);
    try {
      final file = await _repository.downloadPdf(scanId);
      state = ReportState(
        status: ReportStatus.success,
        scanId: scanId,
        file: file,
      );
    } on ApiException catch (error) {
      state = ReportState(
        status: ReportStatus.error,
        scanId: scanId,
        message: error.message,
      );
    } catch (_) {
      state = ReportState(
        status: ReportStatus.error,
        scanId: scanId,
        message: 'The report could not be downloaded. Please retry.',
      );
    }
  }

  void reset() => state = const ReportState();
}

final reportRepositoryProvider = Provider<ReportRepository>((ref) {
  return RealReportRepository(ref.watch(dioProvider));
});
final reportProvider = NotifierProvider<ReportNotifier, ReportState>(
  ReportNotifier.new,
);
