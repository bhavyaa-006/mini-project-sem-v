import 'dart:async';
import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';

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
    final reason = envelope['reason']?.toString();
    final guidance = envelope['guidance']?.toString();
    final targetUrl = error.requestOptions.uri.toString();
    final innerType = error.error?.runtimeType.toString() ?? error.type.name;

    debugPrint(
      'API error url=$targetUrl status=$statusCode type=${error.type.name} inner=$innerType detail=$detail',
    );

    final message = switch (error.type) {
      DioExceptionType.connectionTimeout ||
      DioExceptionType.sendTimeout ||
      DioExceptionType.receiveTimeout ||
      DioExceptionType.transformTimeout =>
        'Request timed out (${error.type.name}) reaching $targetUrl. Please try again.',
      DioExceptionType.connectionError =>
        'Connection error ($innerType) reaching $targetUrl. Check your connection and try again.',
      DioExceptionType.badCertificate =>
        'A secure connection to SafeScan ($targetUrl) could not be established.',
      DioExceptionType.cancel => 'The request was cancelled.',
      DioExceptionType.badResponse => switch (statusCode) {
        401 => 'Your session expired. Please sign in again.',
        404 =>
          code == 'not_found'
              ? 'No matching product found.'
              : detail ?? 'The requested information was not found.',
        422 =>
          code == 'retake_photo'
              ? 'Retake photo${reason == null ? '' : ' ($reason)'}. ${guidance ?? detail ?? 'Use a clear, well-lit photo with the full label visible.'}'
              : detail ?? 'Some of the submitted information is invalid.',
        429 => 'Too many requests. Please wait a minute and try again.',
        500 =>
          'SafeScan could not complete the request (HTTP 500). Please try again.',
        _ => detail ?? 'The request failed (HTTP ${statusCode ?? 'unknown'}).',
      },
      DioExceptionType.unknown =>
        error.error is SocketException
            ? 'SocketException reaching $targetUrl. Check your connection and try again.'
            : error.error is TimeoutException
            ? 'TimeoutException reaching $targetUrl. Please try again.'
            : 'Network error ($innerType) reaching $targetUrl. Check your connection and try again.',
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
