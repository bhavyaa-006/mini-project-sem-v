import 'dart:io';

import 'package:dio/dio.dart';

import '../../../core/constants/api_endpoints.dart';
import '../../../core/network/api_exception.dart';
import '../../result/data/models/mock_scan_data.dart';
import '../../result/data/models/scan_result.dart';

abstract interface class ProductLookupRepository {
  Future<ScanResult?> lookupByBarcode(String barcode);
  Future<ScanResult> analyseLabel(String labelImagePath);
}

class MockProductLookupException implements Exception {
  const MockProductLookupException(this.message);

  final String message;

  @override
  String toString() => message;
}

class MockProductLookupRepository implements ProductLookupRepository {
  const MockProductLookupRepository({
    this.delay = const Duration(milliseconds: 500),
  });

  final Duration delay;

  static final Map<String, ScanResult> _mockResults = buildMockScanResults();

  @override
  Future<ScanResult?> lookupByBarcode(String barcode) async {
    await Future<void>.delayed(delay);
    return _mockResults[barcode.trim()];
  }

  @override
  Future<ScanResult> analyseLabel(String labelImagePath) async {
    await Future<void>.delayed(delay);
    return _mockResults.values.first;
  }
}

class RealProductLookupRepository implements ProductLookupRepository {
  const RealProductLookupRepository(this._dio);

  final Dio _dio;

  @override
  Future<ScanResult?> lookupByBarcode(String barcode) => apiCall(() async {
    Map<String, dynamic>? product;
    try {
      final response = await _dio.get<Map<String, dynamic>>(
        ApiEndpoints.product(barcode),
        queryParameters: const <String, String>{'category': 'food'},
      );
      product = response.data;
    } on DioException catch (error) {
      if (error.response?.statusCode != 404) rethrow;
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
    final extension = labelImagePath.toLowerCase();
    final contentType = extension.endsWith('.png')
        ? DioMediaType('image', 'png')
        : extension.endsWith('.webp')
        ? DioMediaType('image', 'webp')
        : DioMediaType('image', 'jpeg');
    final filename = labelImagePath.split(Platform.pathSeparator).last;
    final form = FormData.fromMap(<String, dynamic>{
      'file': await MultipartFile.fromFile(
        labelImagePath,
        filename: filename,
        contentType: contentType,
      ),
    });
    final response = await _dio.post<Map<String, dynamic>>(
      ApiEndpoints.scanUpload,
      data: form,
      options: Options(contentType: 'multipart/form-data'),
    );
    return ScanResult.fromJson(response.data ?? <String, dynamic>{});
  });
}
