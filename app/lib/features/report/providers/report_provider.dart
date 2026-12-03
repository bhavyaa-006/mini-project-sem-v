import 'dart:io';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/config/repository_config.dart';
import '../../../core/network/api_exception.dart';
import '../../../core/network/dio_client.dart';
import '../data/report_repository.dart';

enum ReportStatus { idle, generating, success, error }

class ReportState {
  const ReportState({this.status = ReportStatus.idle, this.file, this.message});

  final ReportStatus status;
  final File? file;
  final String? message;
}

class ReportNotifier extends Notifier<ReportState> {
  @override
  ReportState build() => const ReportState();

  ReportRepository get _repository => ref.read(reportRepositoryProvider);

  Future<void> generate(String scanId) async {
    state = const ReportState(status: ReportStatus.generating);
    try {
      final file = await _repository.downloadPdf(scanId);
      state = ReportState(status: ReportStatus.success, file: file);
    } on ApiException catch (error) {
      state = ReportState(status: ReportStatus.error, message: error.message);
    } catch (_) {
      state = const ReportState(
        status: ReportStatus.error,
        message: 'The report could not be downloaded. Please retry.',
      );
    }
  }

  void reset() => state = const ReportState();
}

final reportRepositoryProvider = Provider<ReportRepository>((ref) {
  final mode = ref.watch(repositoryModeProvider);
  return mode == RepositoryMode.mock
      ? const MockReportRepository()
      : RealReportRepository(ref.watch(dioProvider));
});
final reportProvider = NotifierProvider<ReportNotifier, ReportState>(
  ReportNotifier.new,
);
