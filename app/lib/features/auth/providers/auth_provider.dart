import 'dart:async';
import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/network/api_exception.dart';
import '../../../core/network/auth_interceptor.dart';
import '../../../core/network/dio_client.dart';
import '../../../core/storage/secure_storage.dart';
import '../data/auth_repository.dart';
import '../data/models/user.dart';

enum AuthStatus { signedOut, loading, signedIn, error }

class AuthState {
  const AuthState({required this.status, this.user, this.message});

  const AuthState.signedOut() : this(status: AuthStatus.signedOut);
  const AuthState.loading() : this(status: AuthStatus.loading);
  const AuthState.signedIn(AuthUser user)
    : this(status: AuthStatus.signedIn, user: user);
  const AuthState.error(String message)
    : this(status: AuthStatus.error, message: message);

  final AuthStatus status;
  final AuthUser? user;
  final String? message;
}

final authRepositoryProvider = Provider<AuthRepository>((ref) {
  return ApiAuthRepository(
    dio: ref.watch(dioProvider),
    storage: ref.watch(appStorageProvider),
  );
});

final authProvider = NotifierProvider<AuthNotifier, AuthState>(
  AuthNotifier.new,
);

class AuthNotifier extends Notifier<AuthState> {
  @override
  AuthState build() {
    final expiredSubscription = authExpiredEvents.listen((_) {
      state = const AuthState.signedOut();
    });
    ref.onDispose(() => unawaited(expiredSubscription.cancel()));
    unawaited(_restoreSession());
    return const AuthState.loading();
  }

  AppStorage get _storage => ref.read(appStorageProvider);
  AuthRepository get _repository => ref.read(authRepositoryProvider);

  Future<void> _restoreSession() async {
    final token = await _storage.read(AppStorageKeys.accessToken);
    final savedUser = await _storage.read(AppStorageKeys.authUser);
    if (token == null ||
        token.isEmpty ||
        savedUser == null ||
        savedUser.isEmpty) {
      state = const AuthState.signedOut();
      return;
    }

    try {
      final decoded = jsonDecode(savedUser);
      if (decoded is! Map) {
        throw const FormatException('Stored user is not an object');
      }
      final user = AuthUser.fromJson(
        decoded.map((key, value) => MapEntry(key.toString(), value)),
      );
      if (user.id.isEmpty) throw const FormatException('Stored user has no ID');
      state = AuthState.signedIn(user);
    } on FormatException {
      await _storage.delete(AppStorageKeys.accessToken);
      await _storage.delete(AppStorageKeys.authUser);
      state = const AuthState.signedOut();
    }
  }

  Future<void> login(AuthCredentials credentials) async {
    state = const AuthState.loading();
    try {
      final user = await _repository.login(credentials);
      await _storage.write(AppStorageKeys.authUser, jsonEncode(user.toJson()));
      state = AuthState.signedIn(user);
    } on ApiException catch (error) {
      state = AuthState.error(error.message);
    } on MockAuthException catch (error) {
      state = AuthState.error(error.message);
    } catch (_) {
      state = const AuthState.error('Something went wrong. Please try again.');
    }
  }

  Future<void> register(RegistrationData data) async {
    state = const AuthState.loading();
    try {
      final user = await _repository.register(data);
      await _storage.write(AppStorageKeys.authUser, jsonEncode(user.toJson()));
      state = AuthState.signedIn(user);
    } on ApiException catch (error) {
      state = AuthState.error(error.message);
    } on MockAuthException catch (error) {
      state = AuthState.error(error.message);
    } catch (_) {
      state = const AuthState.error('Something went wrong. Please try again.');
    }
  }

  Future<void> logout() async {
    state = const AuthState.loading();
    await _repository.logout();
    await _storage.delete(AppStorageKeys.accessToken);
    await _storage.delete(AppStorageKeys.authUser);
    state = const AuthState.signedOut();
  }
}
