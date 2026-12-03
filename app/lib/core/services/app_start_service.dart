import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../router/routes.dart';
import '../storage/secure_storage.dart';

enum AppStartDestination { onboarding, login, home }

abstract interface class AppStartService {
  Future<AppStartDestination> getDestination();
  Future<void> completeOnboarding();
}

class StorageAppStartService implements AppStartService {
  const StorageAppStartService(this.storage);

  final AppStorage storage;

  @override
  Future<AppStartDestination> getDestination() async {
    final onboardingSeen = await storage.read(AppStorageKeys.onboardingSeen);
    if (onboardingSeen != 'true') return AppStartDestination.onboarding;

    final token = await storage.read(AppStorageKeys.accessToken);
    return token == null || token.isEmpty
        ? AppStartDestination.login
        : AppStartDestination.home;
  }

  @override
  Future<void> completeOnboarding() =>
      storage.write(AppStorageKeys.onboardingSeen, 'true');

  static String routeFor(AppStartDestination destination) {
    switch (destination) {
      case AppStartDestination.onboarding:
        return AppRoutes.onboarding;
      case AppStartDestination.login:
        return AppRoutes.login;
      case AppStartDestination.home:
        return AppRoutes.home;
    }
  }
}

final appStartServiceProvider = Provider<AppStartService>((ref) {
  return StorageAppStartService(ref.watch(appStorageProvider));
});

final appStartDestinationProvider = FutureProvider<AppStartDestination>((ref) {
  return ref.watch(appStartServiceProvider).getDestination();
});
