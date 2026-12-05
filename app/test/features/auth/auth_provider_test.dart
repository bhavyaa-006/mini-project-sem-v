import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:safescan_app/core/network/api_exception.dart';
import 'package:safescan_app/core/storage/secure_storage.dart';
import 'package:safescan_app/core/utils/auth_validators.dart';
import 'package:safescan_app/features/auth/data/auth_repository.dart';
import 'package:safescan_app/features/auth/providers/auth_provider.dart';
import '../../support/test_doubles.dart';

void main() {
  group('AuthValidators', () {
    test('validates required email and password', () {
      expect(AuthValidators.email('bad'), isNotNull);
      expect(AuthValidators.email('user@example.com'), isNull);
      expect(AuthValidators.password('short'), isNotNull);
      expect(AuthValidators.password('Long1234'), isNull);
      expect(
        AuthValidators.confirmPassword('different', 'Long1234'),
        isNotNull,
      );
      expect(AuthValidators.confirmPassword('Long1234', 'Long1234'), isNull);
    });

    test('provides password strength hints', () {
      expect(AuthValidators.passwordHint('abc'), 'Weak password');
      expect(AuthValidators.passwordHint('Longpass1'), 'Good password');
      expect(AuthValidators.passwordHint('Longpass1!'), 'Strong password');
    });
  });

  test(
    'auth provider signs in and logs out with the injected test repository',
    () async {
      final storage = MemoryAppStorage(onboardingSeen: true);
      final container = ProviderContainer(
        overrides: [
          appStorageProvider.overrideWithValue(storage),
          authRepositoryProvider.overrideWithValue(const FakeAuthRepository()),
        ],
      );
      addTearDown(container.dispose);

      final notifier = container.read(authProvider.notifier);
      await notifier.login(
        const AuthCredentials(email: 'user@example.com', password: 'Longpass1'),
      );

      expect(container.read(authProvider).status, AuthStatus.signedIn);
      expect(await storage.read(AppStorageKeys.authUser), isNotNull);

      await notifier.logout();

      expect(container.read(authProvider).status, AuthStatus.signedOut);
      expect(await storage.read(AppStorageKeys.accessToken), isNull);
      expect(await storage.read(AppStorageKeys.authUser), isNull);
    },
  );

  test('authentication failures produce a friendly error', () async {
    final storage = MemoryAppStorage(onboardingSeen: true);
    final container = ProviderContainer(
      overrides: [
        appStorageProvider.overrideWithValue(storage),
        authRepositoryProvider.overrideWithValue(
          const FakeAuthRepository(
            failure: ApiException(message: 'Email or password is incorrect.'),
          ),
        ),
      ],
    );
    addTearDown(container.dispose);

    final notifier = container.read(authProvider.notifier);
    await notifier.login(
      const AuthCredentials(email: 'user@example.com', password: 'Longpass1'),
    );

    expect(container.read(authProvider).status, AuthStatus.error);
    expect(
      container.read(authProvider).message,
      'Email or password is incorrect.',
    );
  });
}
