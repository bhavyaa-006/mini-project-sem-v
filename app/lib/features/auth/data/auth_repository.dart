import 'dart:convert';

import 'package:dio/dio.dart';

import '../../../core/constants/api_endpoints.dart';
import '../../../core/network/api_exception.dart';
import '../../../core/storage/secure_storage.dart';
import 'models/user.dart';

class AuthCredentials {
  const AuthCredentials({required this.email, required this.password});

  final String email;
  final String password;
}

class RegistrationData {
  const RegistrationData({
    required this.name,
    required this.email,
    required this.password,
  });

  final String name;
  final String email;
  final String password;
}

abstract interface class AuthRepository {
  Future<AuthUser> login(AuthCredentials credentials);
  Future<AuthUser> register(RegistrationData data);
  Future<void> forgotPassword(String email);
  Future<void> logout();
}

class ApiAuthRepository implements AuthRepository {
  const ApiAuthRepository({required Dio dio, required AppStorage storage})
    : _dio = dio,
      _storage = storage;

  final Dio _dio;
  final AppStorage _storage;

  @override
  Future<AuthUser> login(AuthCredentials credentials) => apiCall(() async {
    final response = await _dio.post<Map<String, dynamic>>(
      ApiEndpoints.login,
      data: <String, dynamic>{
        'email': credentials.email.trim(),
        'password': credentials.password,
      },
    );
    return _saveSession(response.data);
  });

  @override
  Future<AuthUser> register(RegistrationData data) => apiCall(() async {
    final response = await _dio.post<Map<String, dynamic>>(
      ApiEndpoints.register,
      data: <String, dynamic>{
        'name': data.name.trim(),
        'email': data.email.trim(),
        'password': data.password,
      },
    );
    return _saveSession(response.data);
  });

  Future<AuthUser> _saveSession(Map<String, dynamic>? response) async {
    final token = response?['access_token']?.toString();
    final userData = response?['user'];
    if (token == null || token.isEmpty || userData is! Map) {
      throw const ApiException(
        message: 'The server returned an invalid sign-in response.',
        code: 'invalid_response',
      );
    }

    final user = AuthUser.fromJson(
      userData.map((key, value) => MapEntry(key.toString(), value)),
    );
    if (user.id.isEmpty) {
      throw const ApiException(
        message: 'The server returned an invalid user profile.',
        code: 'invalid_response',
      );
    }

    await _storage.write(AppStorageKeys.accessToken, token);
    await _storage.write(AppStorageKeys.authUser, jsonEncode(user.toJson()));
    return user;
  }

  @override
  Future<void> forgotPassword(String email) async {
    throw const ApiException(
      message: 'Password reset is not available for this account yet.',
      code: 'password_reset_unavailable',
    );
  }

  @override
  Future<void> logout() async {
    await _storage.delete(AppStorageKeys.accessToken);
    await _storage.delete(AppStorageKeys.authUser);
  }
}
