import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:safescan_app/app.dart';
import 'package:safescan_app/core/services/app_start_service.dart';
import 'package:safescan_app/core/storage/secure_storage.dart';
import 'package:safescan_app/features/home/providers/home_provider.dart';
import 'package:safescan_app/features/home/presentation/home_screen.dart';
import 'package:safescan_app/features/scan/presentation/scan_screen.dart';
import 'package:safescan_app/features/scan/presentation/label_capture_screen.dart';
import 'package:safescan_app/core/router/routes.dart';
import 'package:go_router/go_router.dart';
import 'package:safescan_app/shared/widgets/app_text_field.dart';
import 'package:safescan_app/shared/widgets/primary_button.dart';
import 'package:safescan_app/shared/widgets/status_badge.dart';
import 'package:safescan_app/shared/widgets/skeleton_loader.dart';
import 'package:safescan_app/features/profile/providers/profile_provider.dart';
import 'package:safescan_app/features/profile/data/models/user_preferences.dart';
import 'package:safescan_app/features/auth/providers/auth_provider.dart';
import 'package:safescan_app/features/auth/data/models/user.dart';
import 'package:safescan_app/features/home/models/recent_scan.dart';
import 'support/test_doubles.dart';

void main() {
  test('First launch routes to onboarding', () async {
    final storage = MemoryAppStorage(onboardingSeen: false);
    final service = StorageAppStartService(storage);

    expect(await service.getDestination(), AppStartDestination.onboarding);
  });

  test('Completing onboarding saves the seen flag', () async {
    final storage = MemoryAppStorage(onboardingSeen: false);
    final service = StorageAppStartService(storage);

    await service.completeOnboarding();

    expect(await service.getDestination(), AppStartDestination.login);
  });

  test('Seen onboarding and signed-out routes to login', () async {
    final storage = MemoryAppStorage(onboardingSeen: true);
    final service = StorageAppStartService(storage);

    expect(await service.getDestination(), AppStartDestination.login);
  });

  test('Seen onboarding and signed-in routes to home', () async {
    final storage = MemoryAppStorage(onboardingSeen: true);
    await storage.write(AppStorageKeys.accessToken, 'test-access-token');
    final service = StorageAppStartService(storage);

    expect(await service.getDestination(), AppStartDestination.home);
  });

  testWidgets('App starts on splash screen', (WidgetTester tester) async {
    await tester.pumpWidget(const ProviderScope(child: SafeScanApp()));
    await tester.pump(const Duration(milliseconds: 500));

    expect(find.text('SafeScan'), findsOneWidget);
    expect(find.text("Know What's Inside."), findsOneWidget);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('Label capture back uses scan hub when route stack is empty', (
    tester,
  ) async {
    final router = GoRouter(
      initialLocation: AppRoutes.labelScanner,
      routes: <RouteBase>[
        GoRoute(
          path: AppRoutes.labelScanner,
          builder: (context, state) => const LabelCaptureScreen(),
        ),
        GoRoute(
          path: AppRoutes.scanHub,
          builder: (context, state) =>
              const Scaffold(body: Text('Scan hub fallback')),
        ),
      ],
    );

    await tester.pumpWidget(
      ProviderScope(child: MaterialApp.router(routerConfig: router)),
    );
    await tester.pump(const Duration(milliseconds: 300));

    await tester.tap(find.byTooltip('Back'));
    await tester.pump(const Duration(milliseconds: 500));

    expect(find.text('Scan hub fallback'), findsOneWidget);
  });

  testWidgets('Home dashboard shows live dashboard data', (
    WidgetTester tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          homeRepositoryProvider.overrideWithValue(
            FakeHomeRepository(
              homeDashboardFixture(
                recentScans: const <RecentScan>[
                  RecentScan(
                    id: 'scan-1',
                    name: 'Test Product',
                    score: 92,
                    status: AppStatus.safe,
                  ),
                ],
                safe: 1,
              ),
            ),
          ),
          profileRepositoryProvider.overrideWithValue(FakeProfileRepository()),
        ],
        child: const MaterialApp(home: HomeScreen()),
      ),
    );

    expect(find.byType(SkeletonLoader), findsWidgets);
    await tester.pump(const Duration(milliseconds: 800));
    expect(find.text('Your products.\nYour safety.'), findsOneWidget);
    expect(find.text('Test Product'), findsOneWidget);
  });

  testWidgets('Home dashboard shows empty state', (WidgetTester tester) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          homeRepositoryProvider.overrideWithValue(
            FakeHomeRepository(homeDashboardFixture()),
          ),
          profileRepositoryProvider.overrideWithValue(FakeProfileRepository()),
        ],
        child: const MaterialApp(home: HomeScreen()),
      ),
    );

    await tester.pump(const Duration(milliseconds: 500));
    expect(
      find.text('No scans yet — scan a barcode or upload a label to start.'),
      findsOneWidget,
    );
  });

  testWidgets('Home header falls back to the cached auth user', (
    WidgetTester tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          homeRepositoryProvider.overrideWithValue(
            FakeHomeRepository(homeDashboardFixture()),
          ),
          profileRepositoryProvider.overrideWithValue(
            FakeProfileRepository(
              profile: const UserProfile(
                name: '',
                email: '',
                allergies: <String>[],
                dietaryPreferences: <String>[],
                skinType: SkinType.unknown,
                ingredientPreferences: <String>[],
              ),
            ),
          ),
          authProvider.overrideWith(_CachedAuthNotifier.new),
        ],
        child: const MaterialApp(home: HomeScreen()),
      ),
    );
    await tester.pump(const Duration(milliseconds: 500));

    expect(find.text('Cached User'), findsOneWidget);
  });

  testWidgets('Scan hub navigates to both scanner routes', (
    WidgetTester tester,
  ) async {
    final router = GoRouter(
      initialLocation: AppRoutes.scanHub,
      routes: <RouteBase>[
        GoRoute(
          path: AppRoutes.scanHub,
          builder: (context, state) => const ScanScreen(),
        ),
        GoRoute(
          path: AppRoutes.barcodeScanner,
          builder: (context, state) =>
              const Scaffold(body: Text('Barcode destination')),
        ),
        GoRoute(
          path: AppRoutes.labelScanner,
          builder: (context, state) =>
              const Scaffold(body: Text('Label destination')),
        ),
      ],
    );

    await tester.pumpWidget(MaterialApp.router(routerConfig: router));
    await tester.pump(const Duration(milliseconds: 300));

    expect(find.text('Scan Barcode'), findsOneWidget);
    await tester.tap(find.text('Scan Barcode'));
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.text('Barcode destination'), findsOneWidget);

    await tester.pumpWidget(
      MaterialApp.router(
        routerConfig: GoRouter(
          initialLocation: AppRoutes.scanHub,
          routes: <RouteBase>[
            GoRoute(
              path: AppRoutes.scanHub,
              builder: (context, state) => const ScanScreen(),
            ),
            GoRoute(
              path: AppRoutes.labelScanner,
              builder: (context, state) =>
                  const Scaffold(body: Text('Label destination')),
            ),
          ],
        ),
      ),
    );
    await tester.pump(const Duration(milliseconds: 300));

    await tester.tap(find.text('Scan Label'));
    await tester.pump(const Duration(milliseconds: 500));
    expect(find.text('Label destination'), findsOneWidget);
  });

  testWidgets('Primary button shows loading state', (
    WidgetTester tester,
  ) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(
          body: PrimaryButton(label: 'Save', onPressed: null, isLoading: true),
        ),
      ),
    );

    expect(find.byType(CircularProgressIndicator), findsOneWidget);
  });

  testWidgets('Password field toggles visibility and status badge shows text', (
    WidgetTester tester,
  ) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(
          body: Column(
            children: <Widget>[
              AppTextField(label: 'Password', obscureText: true),
              StatusBadge(status: AppStatus.safe),
            ],
          ),
        ),
      ),
    );

    expect(find.text('Safe'), findsOneWidget);
    await tester.tap(find.byTooltip('Show password'));
    await tester.pump();
    expect(find.byTooltip('Hide password'), findsOneWidget);
  });
}

class _CachedAuthNotifier extends AuthNotifier {
  @override
  AuthState build() => AuthState.signedIn(
    const AuthUser(
      id: 'cached-user-id',
      name: 'Cached User',
      email: 'cached@example.com',
    ),
  );
}
