import 'dart:io';

import 'package:image_picker/image_picker.dart';

/// Shared image-capture & file-stabilization helper for all OCR upload flows.
///
/// Bounding camera/gallery picks to 1600px JPEG @ quality 82 keeps file sizes
/// around 250–400 KB instead of 12–50 MP raw camera buffers, and waiting for two
/// consecutive matching 50ms file-length checks prevents reading cache files
/// mid-write on Android.
Future<String?> pickAndPrepareLabelImage(
  ImageSource source, {
  ImagePicker? picker,
}) async {
  final image = await (picker ?? ImagePicker()).pickImage(
    source: source,
    maxWidth: 1600,
    maxHeight: 1600,
    imageQuality: 85,
  );
  if (image == null) return null;
  return waitForStableFile(image.path);
}

/// Picks 1–[maxImages] gallery photos, downscaled to 1600px JPEG @ quality 85,
/// and waits for every picked file on disk to stabilize before returning.
Future<List<String>> pickAndPrepareMultipleLabelImages({
  ImagePicker? picker,
  int maxImages = 4,
}) async {
  final picked = await (picker ?? ImagePicker()).pickMultiImage(
    maxWidth: 1600,
    maxHeight: 1600,
    imageQuality: 85,
    limit: maxImages,
  );
  if (picked.isEmpty) return const <String>[];
  final limited = picked.take(maxImages).toList(growable: false);
  final prepared = <String>[];
  for (final file in limited) {
    prepared.add(await waitForStableFile(file.path));
  }
  return prepared;
}

/// Waits until [path] exists, is non-empty, and reports the same byte length
/// across two consecutive [pollInterval] checks.
Future<String> waitForStableFile(
  String path, {
  Duration pollInterval = const Duration(milliseconds: 50),
  int maxAttempts = 12,
}) async {
  final file = File(path);
  int? previousLength;
  for (var attempt = 0; attempt < maxAttempts; attempt++) {
    if (await file.exists()) {
      final currentLength = await file.length();
      if (currentLength > 0 && previousLength == currentLength) {
        return path;
      }
      previousLength = currentLength;
    }
    await Future<void>.delayed(pollInterval);
  }
  if (!await file.exists()) {
    throw StateError('Image file does not exist: $path');
  }
  final finalLength = await file.length();
  if (finalLength <= 0) {
    throw StateError('Image file is empty: $path');
  }
  return path;
}
