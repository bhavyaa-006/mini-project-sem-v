import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:http_parser/http_parser.dart';

import '../../../core/config/env.dart';
import '../../../core/constants/api_endpoints.dart';
import '../../../core/network/api_exception.dart';
import '../../result/data/models/scan_result.dart';
import 'label_image_helper.dart';

abstract interface class ProductLookupRepository {
  Future<ScanResult?> lookupByBarcode(String barcode);
  Future<ScanResult> analyseByName(
    String name, {
    String category = 'auto',
    Map<String, dynamic>? candidate,
  });
  Future<ScanResult> analyseLabel(String labelImagePath);
  Future<ScanResult> analyseLabels(
    List<String> labelImagePaths, {
    String? category,
    String? barcode,
    String? productName,
  });
  Future<ScanResult> verifyDataSide({
    required String labelImagePath,
    required String scanId,
    required String barcode,
  });
  Future<ScanResult> verifyDataSides({
    required List<String> labelImagePaths,
    required String scanId,
    required String barcode,
  });
}

class RealProductLookupRepository implements ProductLookupRepository {
  const RealProductLookupRepository(this._dio);

  final Dio _dio;

  @override
  Future<ScanResult> analyseByName(
    String name, {
    String category = 'auto',
    Map<String, dynamic>? candidate,
  }) => apiCall(() async {
    final response = await _dio.post<Map<String, dynamic>>(
      ApiEndpoints.analyze,
      data: <String, dynamic>{
        'product_name': name.trim(),
        'category': category,
        if (candidate != null) 'candidate': candidate,
      },
    );
    return ScanResult.fromJson(response.data ?? <String, dynamic>{});
  });

  @override
  Future<ScanResult?> lookupByBarcode(String barcode) => apiCall(() async {
    Map<String, dynamic>? product;
    try {
      final response = await _dio.get<Map<String, dynamic>>(
        ApiEndpoints.product(barcode),
        queryParameters: const <String, String>{'category': 'auto'},
      );
      product = response.data;
    } on DioException catch (error) {
      if (error.response?.statusCode != 404) rethrow;
    }

    final response = await _dio.post<Map<String, dynamic>>(
      ApiEndpoints.analyze,
      data: <String, dynamic>{
        'barcode': barcode,
        'category':
            (product?['product_type'] ?? product?['category'])?.toString() ??
            'auto',
        if (product?['name'] != null) 'product_name': product!['name'],
      },
    );
    return ScanResult.fromJson(response.data ?? <String, dynamic>{});
  });

  @override
  Future<ScanResult> analyseLabel(String labelImagePath) =>
      analyseLabels(<String>[labelImagePath]);

  @override
  Future<ScanResult> analyseLabels(
    List<String> labelImagePaths, {
    String? category,
    String? barcode,
    String? productName,
  }) => apiCall(() async {
    final form = await _multiImageForm(labelImagePaths);
    if (category != null && category.trim().isNotEmpty) {
      form.fields.add(MapEntry<String, String>('category', category.trim()));
    }
    if (barcode != null && barcode.trim().isNotEmpty) {
      form.fields.add(MapEntry<String, String>('barcode', barcode.trim()));
    }
    if (productName != null && productName.trim().isNotEmpty) {
      form.fields.add(
        MapEntry<String, String>('product_name', productName.trim()),
      );
    }
    final targetUrl = '${_dio.options.baseUrl}${ApiEndpoints.scanUpload}';
    debugPrint(
      'OCR upload (primary panels=${labelImagePaths.length} category=$category) -> $targetUrl',
    );
    final response = await _dio.post<Map<String, dynamic>>(
      ApiEndpoints.scanUpload,
      data: form,
      options: Options(
        contentType: 'multipart/form-data',
        sendTimeout: const Duration(seconds: 60),
        receiveTimeout: const Duration(seconds: Env.receiveTimeoutSeconds),
      ),
    );
    return ScanResult.fromJson(response.data ?? <String, dynamic>{});
  });

  @override
  Future<ScanResult> verifyDataSide({
    required String labelImagePath,
    required String scanId,
    required String barcode,
  }) => verifyDataSides(
    labelImagePaths: <String>[labelImagePath],
    scanId: scanId,
    barcode: barcode,
  );

  @override
  Future<ScanResult> verifyDataSides({
    required List<String> labelImagePaths,
    required String scanId,
    required String barcode,
  }) => apiCall(() async {
    final form = await _multiImageForm(labelImagePaths);
    if (scanId.isNotEmpty) {
      form.fields.add(MapEntry<String, String>('scan_id', scanId));
    }
    if (barcode.isNotEmpty) {
      form.fields.add(MapEntry<String, String>('barcode', barcode));
    }
    final targetUrl = '${_dio.options.baseUrl}${ApiEndpoints.scanUpload}';
    debugPrint(
      'OCR upload (verify scan_id=$scanId panels=${labelImagePaths.length}) -> $targetUrl',
    );
    final response = await _dio.post<Map<String, dynamic>>(
      ApiEndpoints.scanUpload,
      data: form,
      options: Options(
        contentType: 'multipart/form-data',
        sendTimeout: const Duration(seconds: 60),
        receiveTimeout: const Duration(seconds: Env.receiveTimeoutSeconds),
      ),
    );
    return ScanResult.fromJson(response.data ?? <String, dynamic>{});
  });

  Future<FormData> _multiImageForm(List<String> labelImagePaths) async {
    final form = FormData();
    for (final rawPath in labelImagePaths.take(4)) {
      final stablePath = await waitForStableFile(rawPath);
      final extension = stablePath.toLowerCase();
      final isPng = extension.endsWith('.png');
      final isWebp = extension.endsWith('.webp');
      final contentType = isPng
          ? MediaType('image', 'png')
          : isWebp
          ? MediaType('image', 'webp')
          : MediaType('image', 'jpeg');
      final rawName = stablePath.split(Platform.pathSeparator).last;
      final filename =
          (isPng ||
              isWebp ||
              extension.endsWith('.jpg') ||
              extension.endsWith('.jpeg'))
          ? rawName
          : '$rawName.jpg';
      final byteLength = await File(stablePath).length();
      debugPrint(
        'Prepared OCR upload panel=$filename bytes=$byteLength type=$contentType',
      );
      form.files.add(
        MapEntry<String, MultipartFile>(
          'files',
          await MultipartFile.fromFile(
            stablePath,
            filename: filename,
            contentType: contentType,
          ),
        ),
      );
    }
    return form;
  }
}
