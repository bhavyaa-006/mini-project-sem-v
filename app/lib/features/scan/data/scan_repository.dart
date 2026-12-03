import 'dart:io';

import 'package:dio/dio.dart';

import '../../../core/constants/api_endpoints.dart';
import '../../../core/network/api_exception.dart';
import '../../result/data/models/scan_result.dart';

abstract interface class ProductLookupRepository {
  Future<ScanResult?> lookupByBarcode(String barcode);
  Future<ScanResult> analyseLabel(String labelImagePath);
  Future<ScanResult> verifyDataSide({
    required String labelImagePath,
    required String scanId,
    required String barcode,
  });
}

class RealProductLookupRepository implements ProductLookupRepository {
  const RealProductLookupRepository(this._dio);

  final Dio _dio;

  @override
  Future<ScanResult?> lookupByBarcode(String barcode) => apiCall(() async {
    Map<String, dynamic>? product;
    for (final category in const <String>['food', 'cosmetic']) {
      try {
        final response = await _dio.get<Map<String, dynamic>>(
          ApiEndpoints.product(barcode),
          queryParameters: <String, String>{'category': category},
        );
        product = response.data;
        break;
      } on DioException catch (error) {
        if (error.response?.statusCode != 404) rethrow;
      }
    }

    final response = await _dio.post<Map<String, dynamic>>(
      ApiEndpoints.analyze,
      data: <String, dynamic>{
        'barcode': barcode,
        'category': product?['category']?.toString() ?? 'food',
        if (product?['name'] != null) 'product_name': product!['name'],
      },
    );
    return ScanResult.fromJson(response.data ?? <String, dynamic>{});
  });

  @override
  Future<ScanResult> analyseLabel(String labelImagePath) => apiCall(() async {
    final form = await _imageForm(labelImagePath);
    final response = await _dio.post<Map<String, dynamic>>(
      ApiEndpoints.scanUpload,
      data: form,
      options: Options(
        contentType: 'multipart/form-data',
        sendTimeout: const Duration(seconds: 60),
        receiveTimeout: const Duration(seconds: 60),
      ),
    );
    return ScanResult.fromJson(response.data ?? <String, dynamic>{});
  });

  @override
  Future<ScanResult> verifyDataSide({
    required String labelImagePath,
    required String scanId,
    required String barcode,
  }) => apiCall(() async {
    final form = await _imageForm(labelImagePath);
    if (scanId.isNotEmpty) {
      form.fields.add(MapEntry<String, String>('scan_id', scanId));
    }
    if (barcode.isNotEmpty) {
      form.fields.add(MapEntry<String, String>('barcode', barcode));
    }
    final response = await _dio.post<Map<String, dynamic>>(
      ApiEndpoints.scanUpload,
      data: form,
      options: Options(
        contentType: 'multipart/form-data',
        sendTimeout: const Duration(seconds: 60),
        receiveTimeout: const Duration(seconds: 60),
      ),
    );
    return ScanResult.fromJson(response.data ?? <String, dynamic>{});
  });

  Future<FormData> _imageForm(String labelImagePath) async {
    final extension = labelImagePath.toLowerCase();
    final contentType = extension.endsWith('.png')
        ? DioMediaType('image', 'png')
        : extension.endsWith('.webp')
        ? DioMediaType('image', 'webp')
        : DioMediaType('image', 'jpeg');
    final filename = labelImagePath.split(Platform.pathSeparator).last;
    return FormData.fromMap(<String, dynamic>{
      'file': await MultipartFile.fromFile(
        labelImagePath,
        filename: filename,
        contentType: contentType,
      ),
    });
  }
}
