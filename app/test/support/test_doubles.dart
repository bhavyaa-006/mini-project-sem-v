import 'dart:io';

import 'package:safescan_app/core/storage/secure_storage.dart';
import 'package:safescan_app/features/alternatives/data/alternatives_repository.dart';
import 'package:safescan_app/features/alternatives/data/models/alternative_product.dart';
import 'package:safescan_app/features/auth/data/auth_repository.dart';
import 'package:safescan_app/features/auth/data/models/user.dart';
import 'package:safescan_app/features/history/data/history_repository.dart';
import 'package:safescan_app/features/history/data/models/history_item.dart';
import 'package:safescan_app/features/home/data/home_repository.dart';
import 'package:safescan_app/features/home/models/recent_scan.dart';
import 'package:safescan_app/features/profile/data/models/user_preferences.dart';
import 'package:safescan_app/features/profile/data/profile_repository.dart';
import 'package:safescan_app/features/report/data/report_repository.dart';
import 'package:safescan_app/features/result/data/analysis_repository.dart';
import 'package:safescan_app/features/result/data/models/product.dart';
import 'package:safescan_app/features/result/data/models/safety_models.dart';
import 'package:safescan_app/features/result/data/models/scan_result.dart';
import 'package:safescan_app/features/scan/data/scan_repository.dart';

class MemoryAppStorage implements AppStorage {
  MemoryAppStorage({bool onboardingSeen = false})
    : _values = <String, String>{
        AppStorageKeys.onboardingSeen: onboardingSeen ? 'true' : 'false',
      };

  final Map<String, String> _values;

  @override
  Future<String?> read(String key) async => _values[key];

  @override
  Future<void> write(String key, String value) async => _values[key] = value;

  @override
  Future<void> delete(String key) async => _values.remove(key);
}

ScanResult scanResultFixture({
  String id = 'scan-food-1',
  String barcode = '890000000001',
  String name = 'Test Product',
  String brand = 'Test Brand',
  ProductCategory category = ProductCategory.food,
  int score = 82,
  LegalMetrologyInfo? legalMetrology,
}) {
  return ScanResult(
    id: id,
    product: Product(
      id: 'product-1',
      barcode: barcode,
      name: name,
      brand: brand,
      category: category,
    ),
    timestamp: DateTime.utc(2026, 12, 1),
    overallSafetyScore: score,
    safetyClassification: score >= 80
        ? SafetyClassification.safe
        : score >= 60
        ? SafetyClassification.needsAttention
        : SafetyClassification.flagged,
    nutriScore: category == ProductCategory.food ? NutriScore.a : null,
    cosmeticSafetyScore: category == ProductCategory.cosmetic
        ? CosmeticSafetyScore(score)
        : null,
    ingredients: const <Ingredient>[],
    flaggedIngredients: const <FlaggedIngredient>[],
    legalMetrology:
        legalMetrology ??
        const LegalMetrologyInfo(
          compliant: true,
          mrp: null,
          netQuantity: null,
          manufacturer: null,
          expiryDate: null,
          mandatoryDeclarations: <String>[],
          fieldStatuses: <String, LegalFieldStatus>{},
        ),
    explanation: const ScoreExplanation(
      why: 'Analysis completed from product data.',
      verifiedItems: <String>['Product record found'],
      uncertainItems: <String>[],
    ),
    summary: 'Analysis completed from product data.',
  );
}

class FakeAnalysisRepository implements AnalysisRepository {
  FakeAnalysisRepository({
    Map<String, ScanResult>? results,
    this.delay = Duration.zero,
  }) : results = results ?? <String, ScanResult>{};

  final Map<String, ScanResult> results;
  final Duration delay;

  @override
  Future<ScanResult?> getResult(String id) async {
    if (delay > Duration.zero) await Future<void>.delayed(delay);
    return results[id];
  }

  @override
  Future<ScanResult> confirmLegalMetrologyField({
    required String scanId,
    required String field,
    required String value,
  }) async {
    if (delay > Duration.zero) await Future<void>.delayed(delay);
    return results[scanId] ?? scanResultFixture(id: scanId);
  }
}

class FakeProductLookupRepository implements ProductLookupRepository {
  FakeProductLookupRepository({this.result, this.delay = Duration.zero});

  final ScanResult? result;
  final Duration delay;

  @override
  Future<ScanResult?> lookupByBarcode(String barcode) async {
    if (delay > Duration.zero) await Future<void>.delayed(delay);
    if (result == null || barcode == 'unknown-barcode') return null;
    return result;
  }

  @override
  Future<ScanResult> analyseByName(
    String name, {
    String category = 'auto',
    Map<String, dynamic>? candidate,
  }) async => result ?? scanResultFixture(id: 'name-search-1');

  @override
  Future<ScanResult> analyseLabel(String labelImagePath) =>
      analyseLabels(<String>[labelImagePath]);

  @override
  Future<ScanResult> analyseLabels(
    List<String> labelImagePaths, {
    String? category,
    String? barcode,
    String? productName,
  }) async {
    if (delay > Duration.zero) await Future<void>.delayed(delay);
    return result ?? scanResultFixture(id: 'scan-label-1');
  }

  @override
  Future<ScanResult> verifyDataSide({
    required String labelImagePath,
    required String scanId,
    required String barcode,
  }) => verifyDataSides(
    labelImagePaths: <String>[labelImagePath],
    scanId: scanId,
    barcode: barcode,
  );

  @override
  Future<ScanResult> verifyDataSides({
    required List<String> labelImagePaths,
    required String scanId,
    required String barcode,
  }) async {
    if (delay > Duration.zero) await Future<void>.delayed(delay);
    return result ?? scanResultFixture(id: scanId);
  }
}

class FakeHomeRepository implements HomeRepository {
  const FakeHomeRepository(this.data);

  final HomeDashboardData data;

  @override
  Future<HomeDashboardData> loadDashboard() async => data;
}

class FakeProfileRepository implements ProfileRepository {
  FakeProfileRepository({UserProfile? profile})
    : _profile =
          profile ??
          const UserProfile(
            name: 'Test User',
            email: 'test@example.com',
            allergies: <String>[],
            dietaryPreferences: <String>[],
            skinType: SkinType.unknown,
            ingredientPreferences: <String>[],
          );

  UserProfile _profile;

  @override
  Future<UserProfile> getProfile() async => _profile;

  @override
  Future<UserProfile> saveProfile(UserProfile profile) async {
    _profile = profile;
    return profile;
  }
}

class FakeHistoryRepository implements HistoryRepository {
  FakeHistoryRepository([List<HistoryItem> items = const <HistoryItem>[]])
    : _items = List<HistoryItem>.of(items);

  final List<HistoryItem> _items;

  @override
  Future<List<HistoryItem>> getHistory() async =>
      List<HistoryItem>.unmodifiable(_items);

  @override
  Future<void> addHistoryItem(HistoryItem item) async => _items.insert(0, item);

  @override
  Future<void> deleteHistoryItem(String id) async =>
      _items.removeWhere((item) => item.id == id);

  @override
  Future<void> clearHistory() async => _items.clear();
}

class FakeAlternativesRepository implements AlternativesRepository {
  const FakeAlternativesRepository(this.items);

  final List<AlternativeProduct> items;

  @override
  Future<List<AlternativeProduct>> getAlternatives(String productId) async =>
      items;
}

class FakeReportRepository implements ReportRepository {
  const FakeReportRepository(this.file);

  final File file;

  @override
  Future<File> downloadPdf(String scanId) async => file;
}

class FakeAuthRepository implements AuthRepository {
  const FakeAuthRepository({
    this.failure,
    this.user = const AuthUser(
      id: 'test-user',
      name: 'Test User',
      email: 'test@example.com',
    ),
  });

  final Object? failure;
  final AuthUser user;

  void _throwFailure() {
    if (failure case final error?) throw error;
  }

  @override
  Future<AuthUser> login(AuthCredentials credentials) async {
    _throwFailure();
    return user;
  }

  @override
  Future<AuthUser> register(RegistrationData data) async {
    _throwFailure();
    return user;
  }

  @override
  Future<void> forgotPassword(String email) async => _throwFailure();

  @override
  Future<void> logout() async {}
}

HomeDashboardData homeDashboardFixture({
  List<RecentScan> recentScans = const <RecentScan>[],
  int safe = 0,
  int attention = 0,
  int flagged = 0,
}) => HomeDashboardData(
  totalScans: safe + attention + flagged,
  safeProducts: safe,
  needingAttention: attention,
  flaggedProducts: flagged,
  recentScans: recentScans,
);
