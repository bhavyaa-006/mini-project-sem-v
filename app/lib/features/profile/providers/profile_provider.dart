import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/config/repository_config.dart';
import '../../../core/network/api_exception.dart';
import '../../../core/network/dio_client.dart';
import '../data/models/user_preferences.dart';
import '../data/profile_repository.dart';

final profileRepositoryProvider = Provider<ProfileRepository>((ref) {
  final mode = ref.watch(repositoryModeProvider);
  return mode == RepositoryMode.mock
      ? const MockProfileRepository()
      : RealProfileRepository(ref.watch(dioProvider));
});

class ProfileNotifier extends AsyncNotifier<UserProfile> {
  @override
  Future<UserProfile> build() async {
    return ref.watch(profileRepositoryProvider).getProfile();
  }

  Future<bool> save(UserProfile profile) async {
    state = const AsyncLoading<UserProfile>();
    try {
      final saved = await ref
          .read(profileRepositoryProvider)
          .saveProfile(profile);
      state = AsyncData<UserProfile>(saved);
      return true;
    } on ApiException catch (error) {
      state = AsyncError<UserProfile>(error.message, StackTrace.current);
      return false;
    } catch (_) {
      state = AsyncError<UserProfile>(
        'Profile could not be saved. Please try again.',
        StackTrace.current,
      );
      return false;
    }
  }
}

final profileProvider = AsyncNotifierProvider<ProfileNotifier, UserProfile>(
  ProfileNotifier.new,
);
