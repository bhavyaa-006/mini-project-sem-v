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

class MockAuthRepository implements AuthRepository {
  const MockAuthRepository({this.simulateNetworkError = false});

  final bool simulateNetworkError;

  @override
  Future<AuthUser> login(AuthCredentials credentials) async {
    await Future<void>.delayed(const Duration(milliseconds: 700));

    if (simulateNetworkError) {
      throw const MockAuthException(
        'Could not reach the service. Check your connection and try again.',
      );
    }
    if (credentials.email.toLowerCase().trim() == 'wrong@example.com' ||
        credentials.password == 'wrongpass') {
      throw const MockAuthException('Email or password is incorrect.');
    }

    return AuthUser(
      id: 'mock-user-1',
      name: 'Aarav',
      email: credentials.email.trim(),
    );
  }

  @override
  Future<AuthUser> register(RegistrationData data) async {
    await Future<void>.delayed(const Duration(milliseconds: 700));

    if (simulateNetworkError) {
      throw const MockAuthException(
        'Could not reach the service. Check your connection and try again.',
      );
    }

    return AuthUser(
      id: 'mock-user-1',
      name: data.name.trim(),
      email: data.email.trim(),
    );
  }

  @override
  Future<void> forgotPassword(String email) async {
    await Future<void>.delayed(const Duration(milliseconds: 600));
  }

  @override
  Future<void> logout() async {}
}

class ApiAuthRepository implements AuthRepository {
  const ApiAuthRepository({required Dio dio, required AppStorage storage})
    : _dio = dio,
      _storage = storage;

  final Dio _dio;
  final AppStorage _storage;
  static const MockAuthRepository _forgotPasswordMock = MockAuthRepository();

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
  Future<void> forgotPassword(String email) =>
      _forgotPasswordMock.forgotPassword(email);

  @override
  Future<void> logout() async {
    await _storage.delete(AppStorageKeys.accessToken);
    await _storage.delete(AppStorageKeys.authUser);
  }
}

class MockAuthException implements Exception {
  const MockAuthException(this.message);

  final String message;

  @override
  String toString() => message;
}
