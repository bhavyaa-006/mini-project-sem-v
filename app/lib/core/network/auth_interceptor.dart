import 'dart:async';

import 'package:dio/dio.dart';

import '../storage/secure_storage.dart';

final StreamController<void> _authExpiredController =
    StreamController<void>.broadcast();

Stream<void> get authExpiredEvents => _authExpiredController.stream;

class AuthInterceptor extends Interceptor {
  AuthInterceptor(this._storage);

  final AppStorage _storage;

  @override
  void onRequest(
    RequestOptions options,
    RequestInterceptorHandler handler,
  ) async {
    final token = await _storage.read(AppStorageKeys.accessToken);
    if (token != null && token.isNotEmpty) {
      options.headers['Authorization'] = 'Bearer $token';
    }
    handler.next(options);
  }

  @override
  void onError(DioException err, ErrorInterceptorHandler handler) async {
    if (err.response?.statusCode == 401) {
      await _storage.delete(AppStorageKeys.accessToken);
      await _storage.delete(AppStorageKeys.authUser);
      _authExpiredController.add(null);
    }
    handler.next(err);
  }
}
