import 'package:dio/dio.dart';

class ApiException implements Exception {
  const ApiException({
    required this.message,
    this.code = 'request_failed',
    this.statusCode,
  });

  final String message;
  final String code;
  final int? statusCode;

  factory ApiException.fromDio(DioException error) {
    final statusCode = error.response?.statusCode;
    final data = error.response?.data;
    final envelope = data is Map ? data : const <Object?, Object?>{};
    final code = envelope['code']?.toString() ?? 'request_failed';
    final detail = envelope['detail']?.toString();

    final message = switch (error.type) {
      DioExceptionType.connectionTimeout ||
      DioExceptionType.sendTimeout ||
      DioExceptionType.receiveTimeout ||
      DioExceptionType.transformTimeout =>
        'The request timed out. Please try again.',
      DioExceptionType.connectionError =>
        'Could not connect to SafeScan. Check your connection and try again.',
      DioExceptionType.badCertificate =>
        'A secure connection to SafeScan could not be established.',
      DioExceptionType.cancel => 'The request was cancelled.',
      DioExceptionType.badResponse => switch (statusCode) {
        401 => 'Your session expired. Please sign in again.',
        404 => detail ?? 'The requested information was not found.',
        422 => detail ?? 'Some of the submitted information is invalid.',
        500 => 'SafeScan could not complete the request. Please try again.',
        _ => detail ?? 'The request could not be completed.',
      },
      DioExceptionType.unknown =>
        'Could not connect to SafeScan. Check your connection and try again.',
    };

    return ApiException(message: message, code: code, statusCode: statusCode);
  }

  @override
  String toString() => message;
}

Future<T> apiCall<T>(Future<T> Function() request) async {
  try {
    return await request();
  } on DioException catch (error) {
    throw ApiException.fromDio(error);
  }
}
