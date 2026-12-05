import 'package:dio/dio.dart';

import '../../../core/constants/api_endpoints.dart';
import '../../../core/network/api_exception.dart';
import 'models/alternative_product.dart';

abstract interface class AlternativesRepository {
  Future<List<AlternativeProduct>> getAlternatives(String productId);
}

class RealAlternativesRepository implements AlternativesRepository {
  const RealAlternativesRepository(this._dio);

  final Dio _dio;

  @override
  Future<List<AlternativeProduct>> getAlternatives(String productId) =>
      apiCall(() async {
        final response = await _dio.get<List<dynamic>>(
          ApiEndpoints.alternativesFor(productId),
        );
        return (response.data ?? const <dynamic>[])
            .whereType<Map>()
            .map(
              (item) => AlternativeProduct.fromJson(
                item.map((key, value) => MapEntry(key.toString(), value)),
              ),
            )
            .toList();
      });
}
