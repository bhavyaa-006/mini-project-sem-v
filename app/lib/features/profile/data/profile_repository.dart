import 'package:dio/dio.dart';

import '../../../core/constants/api_endpoints.dart';
import '../../../core/network/api_exception.dart';
import 'models/user_preferences.dart';

abstract interface class ProfileRepository {
  Future<UserProfile> getProfile();
  Future<UserProfile> saveProfile(UserProfile profile);
}

class MockProfileRepository implements ProfileRepository {
  const MockProfileRepository({this.delay = const Duration(milliseconds: 400)});

  final Duration delay;

  static UserProfile _mockProfile = const UserProfile(
    name: 'Aarav',
    email: 'aarav@example.com',
    allergies: <String>['Peanuts'],
    dietaryPreferences: <String>['Vegetarian'],
    skinType: SkinType.sensitive,
    ingredientPreferences: <String>['Fragrance'],
  );

  @override
  Future<UserProfile> getProfile() async {
    await Future<void>.delayed(delay);
    return _mockProfile;
  }

  @override
  Future<UserProfile> saveProfile(UserProfile profile) async {
    await Future<void>.delayed(delay);
    _mockProfile = profile;
    return profile;
  }
}

class RealProfileRepository implements ProfileRepository {
  const RealProfileRepository(this._dio);

  final Dio _dio;

  @override
  Future<UserProfile> getProfile() => apiCall(() async {
    final response = await _dio.get<Map<String, dynamic>>(ApiEndpoints.profile);
    return UserProfile.fromJson(response.data ?? <String, dynamic>{});
  });

  @override
  Future<UserProfile> saveProfile(UserProfile profile) => apiCall(() async {
    final response = await _dio.put<Map<String, dynamic>>(
      ApiEndpoints.profile,
      data: <String, dynamic>{
        'name': profile.name,
        'skin_type': profile.skinType.name,
        'dietary_preferences': profile.dietaryPreferences,
        'allergies': profile.allergies,
        'ingredient_preferences': profile.ingredientPreferences,
      },
    );
    return UserProfile.fromJson(response.data ?? <String, dynamic>{});
  });
}
