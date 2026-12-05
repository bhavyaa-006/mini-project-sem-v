import '../../../shared/widgets/status_badge.dart';
import '../../history/data/history_repository.dart';
import '../../history/data/models/history_item.dart';
import '../../result/data/models/product.dart';
import '../models/recent_scan.dart';

abstract interface class HomeRepository {
  Future<HomeDashboardData> loadDashboard();
}

class HistoryHomeRepository implements HomeRepository {
  const HistoryHomeRepository(this._historyRepository);

  final HistoryRepository _historyRepository;

  @override
  Future<HomeDashboardData> loadDashboard() async {
    final history = await _historyRepository.getHistory();
    final recentScans = history.map(_toRecentScan).toList(growable: false);
    return HomeDashboardData(
      totalScans: history.length,
      safeProducts: history
          .where((item) => item.classification == SafetyClassification.safe)
          .length,
      needingAttention: history
          .where(
            (item) =>
                item.classification == SafetyClassification.needsAttention,
          )
          .length,
      flaggedProducts: history
          .where((item) => item.classification == SafetyClassification.flagged)
          .length,
      recentScans: recentScans,
    );
  }

  RecentScan _toRecentScan(HistoryItem item) {
    final status = switch (item.classification) {
      SafetyClassification.safe => AppStatus.safe,
      SafetyClassification.needsAttention => AppStatus.needsAttention,
      SafetyClassification.flagged => AppStatus.flagged,
      SafetyClassification.unknown => AppStatus.informationMissing,
    };
    return RecentScan(
      id: item.resultId ?? item.id,
      name: item.product.name.isNotEmpty
          ? item.product.name
          : 'Product name not identified',
      score: item.safetyScore,
      status: status,
      imageUrl: item.product.imageUrl,
    );
  }
}
