import 'dart:async';
import 'dart:io';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/permissions/camera_permission.dart';

import '../../../core/network/api_exception.dart';
import '../../../core/network/dio_client.dart';
import '../../result/data/models/scan_result.dart';
import '../../home/providers/home_provider.dart';
import '../../history/providers/history_provider.dart';
import '../../result/providers/result_provider.dart';
import '../data/label_image_helper.dart';
import '../data/scan_repository.dart';

final productLookupRepositoryProvider = Provider<ProductLookupRepository>((
  ref,
) {
  return RealProductLookupRepository(ref.watch(dioProvider));
});

final barcodeLookupProvider = FutureProvider.family<ScanResult?, String>((
  ref,
  barcode,
) {
  return ref.watch(productLookupRepositoryProvider).lookupByBarcode(barcode);
});

enum BarcodeScanStatus { idle, detected, error }

class BarcodeScanState {
  const BarcodeScanState({
    this.status = BarcodeScanStatus.idle,
    this.barcode,
    this.message,
  });

  final BarcodeScanStatus status;
  final String? barcode;
  final String? message;

  BarcodeScanState copyWith({
    BarcodeScanStatus? status,
    String? barcode,
    String? message,
  }) {
    return BarcodeScanState(
      status: status ?? this.status,
      barcode: barcode ?? this.barcode,
      message: message ?? this.message,
    );
  }
}

class BarcodeScanNotifier extends Notifier<BarcodeScanState> {
  Timer? _debounce;

  @override
  BarcodeScanState build() {
    ref.onDispose(() => _debounce?.cancel());
    return const BarcodeScanState();
  }

  Future<void> detect(String barcode) async {
    final value = barcode.trim();
    if (value.isEmpty || state.status == BarcodeScanStatus.detected) return;

    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 350), () {
      if (state.status == BarcodeScanStatus.detected) return;
      state = BarcodeScanState(
        status: BarcodeScanStatus.detected,
        barcode: value,
      );
    });
  }

  void reset() {
    _debounce?.cancel();
    state = const BarcodeScanState();
  }

  void setError(String message) {
    state = BarcodeScanState(status: BarcodeScanStatus.error, message: message);
  }

  void clearError() {
    state = const BarcodeScanState();
  }
}

final barcodeScanProvider =
    NotifierProvider<BarcodeScanNotifier, BarcodeScanState>(
      BarcodeScanNotifier.new,
    );

enum LabelScanStatus { idle, selected, processing, success, error }

class LabelScanState {
  const LabelScanState({
    this.status = LabelScanStatus.idle,
    this.imagePaths = const <String>[],
    this.categoryHint,
    this.result,
    this.message,
    this.progress = 0,
  });

  final LabelScanStatus status;
  final List<String> imagePaths;
  String? get imagePath => imagePaths.isEmpty ? null : imagePaths.first;
  final String? categoryHint;
  final ScanResult? result;
  final String? message;
  final double progress;
}

class LabelScanNotifier extends Notifier<LabelScanState> {
  static const int maxImageBytes = 15 * 1024 * 1024;
  static const int maxPanels = 4;

  @override
  LabelScanState build() => const LabelScanState();

  Future<String?> _validateImage(String path) async {
    try {
      await waitForStableFile(path);
    } on StateError {
      final file = File(path);
      if (!await file.exists()) {
        return 'That image is no longer available. Please choose it again.';
      }
      return 'The selected image is empty. Please choose another photo.';
    }

    final length = await File(path).length();
    if (length > maxImageBytes) {
      return 'This image is too large. Choose or capture a photo under 15 MB.';
    }
    return null;
  }

  Future<bool> selectImage(String path) => selectImages(<String>[path]);

  void setCategoryHint(String? category) {
    final normalized = category?.trim().toLowerCase();
    final mapped = normalized == 'cosmetics' || normalized == 'cosmetic'
        ? 'cosmetic'
        : normalized == 'food'
        ? 'food'
        : null;
    state = LabelScanState(
      status: state.status,
      imagePaths: state.imagePaths,
      categoryHint: mapped,
      result: state.result,
      message: state.message,
      progress: state.progress,
    );
  }

  Future<bool> selectImages(List<String> paths) async {
    final limited = paths.take(maxPanels).toList(growable: false);
    if (limited.isEmpty) return false;
    for (final path in limited) {
      final error = await _validateImage(path);
      if (error != null) {
        state = LabelScanState(
          status: LabelScanStatus.error,
          categoryHint: state.categoryHint,
          message: error,
        );
        return false;
      }
    }
    state = LabelScanState(
      status: LabelScanStatus.selected,
      imagePaths: limited,
      categoryHint: state.categoryHint,
    );
    return true;
  }

  Future<bool> addImages(List<String> newPaths) async {
    final combined = <String>[
      ...state.imagePaths,
      ...newPaths.where((p) => !state.imagePaths.contains(p)),
    ].take(maxPanels).toList(growable: false);
    return selectImages(combined);
  }

  void removeImageAt(int index) {
    if (index < 0 || index >= state.imagePaths.length) return;
    final next = <String>[...state.imagePaths]..removeAt(index);
    if (next.isEmpty) {
      state = const LabelScanState();
    } else {
      state = LabelScanState(status: LabelScanStatus.selected, imagePaths: next);
    }
  }

  Future<void> analyse() async {
    final paths = state.imagePaths;
    if (paths.isEmpty) {
      state = const LabelScanState(
        status: LabelScanStatus.error,
        message: 'Choose a label photo first.',
      );
      return;
    }

    state = LabelScanState(
      status: LabelScanStatus.processing,
      imagePaths: paths,
      categoryHint: state.categoryHint,
      progress: 0.15,
    );
    await Future<void>.delayed(const Duration(milliseconds: 250));
    state = LabelScanState(
      status: LabelScanStatus.processing,
      imagePaths: paths,
      categoryHint: state.categoryHint,
      progress: 0.72,
    );

    try {
      final result = await ref
          .read(productLookupRepositoryProvider)
          .analyseLabels(paths, category: state.categoryHint);
      state = LabelScanState(
        status: LabelScanStatus.success,
        imagePaths: paths,
        categoryHint: state.categoryHint,
        result: result,
        progress: 1,
      );
    } on ApiException catch (error) {
      state = LabelScanState(
        status: LabelScanStatus.error,
        imagePaths: paths,
        categoryHint: state.categoryHint,
        message: error.message,
        progress: 0,
      );
    } catch (error) {
      state = LabelScanState(
        status: LabelScanStatus.error,
        imagePaths: paths,
        categoryHint: state.categoryHint,
        message:
            'The label could not be uploaded (${error.runtimeType}). Please retry or scan the barcode instead.',
        progress: 0,
      );
    } finally {
      if (state.status == LabelScanStatus.processing) {
        state = LabelScanState(
          status: LabelScanStatus.error,
          imagePaths: paths,
          categoryHint: state.categoryHint,
          message: 'Label upload did not finish cleanly. Please retry.',
          progress: 0,
        );
      }
    }
  }

  void reset() => state = const LabelScanState();

  void setError(String message) =>
      state = LabelScanState(status: LabelScanStatus.error, message: message);
}

final labelScanProvider = NotifierProvider<LabelScanNotifier, LabelScanState>(
  LabelScanNotifier.new,
);

enum ProcessingStatus { loading, success, notFound, error, cancelled }

class ScanProcessingState {
  const ScanProcessingState({
    this.status = ProcessingStatus.loading,
    this.result,
    this.message,
  });

  final ProcessingStatus status;
  final ScanResult? result;
  final String? message;
}

class ScanProcessingNotifier extends Notifier<ScanProcessingState> {
  bool _cancelled = false;

  @override
  ScanProcessingState build() {
    ref.onDispose(() => _cancelled = true);
    return const ScanProcessingState();
  }

  Future<void> processBarcode(String barcode) async {
    _cancelled = false;
    state = const ScanProcessingState(status: ProcessingStatus.loading);

    try {
      await Future<void>.delayed(const Duration(milliseconds: 650));
      if (_cancelled) return;

      final found = await ref
          .read(productLookupRepositoryProvider)
          .lookupByBarcode(barcode);
      if (_cancelled) return;
      if (found == null) {
        state = const ScanProcessingState(status: ProcessingStatus.notFound);
        return;
      }

      final analysed = await ref
          .read(analysisRepositoryProvider)
          .getResult(found.id);
      if (_cancelled) return;
      if (analysed == null) {
        state = const ScanProcessingState(status: ProcessingStatus.notFound);
        return;
      }

      if (_cancelled) return;
      _refreshHistory();
      state = ScanProcessingState(
        status: ProcessingStatus.success,
        result: analysed,
      );
    } on ApiException catch (error) {
      if (_cancelled) return;
      state = error.statusCode == 404
          ? const ScanProcessingState(status: ProcessingStatus.notFound)
          : ScanProcessingState(
              status: ProcessingStatus.error,
              message: error.message,
            );
    } catch (_) {
      if (_cancelled) return;
      state = const ScanProcessingState(
        status: ProcessingStatus.error,
        message: 'The scan could not be analysed. Please try again.',
      );
    }
  }

  Future<void> processLabel() async {
    _cancelled = false;
    state = const ScanProcessingState(status: ProcessingStatus.loading);

    try {
      final labelState = ref.read(labelScanProvider);
      if (labelState.result == null && labelState.imagePaths.isEmpty) {
        state = const ScanProcessingState(
          status: ProcessingStatus.error,
          message: 'Choose a label photo before starting the analysis.',
        );
        return;
      }
      final result =
          labelState.result ??
          await ref
              .read(productLookupRepositoryProvider)
              .analyseLabels(
                labelState.imagePaths,
                category: labelState.categoryHint,
              );
      if (_cancelled) return;

      _refreshHistory();
      if (_cancelled) return;
      state = ScanProcessingState(
        status: ProcessingStatus.success,
        result: result,
      );
    } on ApiException catch (error) {
      if (_cancelled) return;
      state = ScanProcessingState(
        status: ProcessingStatus.error,
        message: error.message,
      );
    } catch (_) {
      if (_cancelled) return;
      state = const ScanProcessingState(
        status: ProcessingStatus.error,
        message: 'The label could not be analysed. Please retry.',
      );
    }
  }

  void _refreshHistory() {
    ref.invalidate(historyProvider);
    ref.invalidate(homeDashboardProvider);
  }

  void cancel() {
    _cancelled = true;
    state = const ScanProcessingState(status: ProcessingStatus.cancelled);
  }

  void reset() {
    _cancelled = false;
    state = const ScanProcessingState(status: ProcessingStatus.loading);
  }
}

final scanProcessingProvider =
    NotifierProvider<ScanProcessingNotifier, ScanProcessingState>(
      ScanProcessingNotifier.new,
    );

final cameraPermissionProvider = FutureProvider<CameraPermissionStatus>((ref) {
  return ref.watch(cameraPermissionServiceProvider).status();
});
