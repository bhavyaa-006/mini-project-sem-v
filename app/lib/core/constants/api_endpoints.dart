abstract final class ApiEndpoints {
  static const health = '/api/v1/health/';
  static const register = '/api/v1/auth/register';
  static const login = '/api/v1/auth/login';
  static const products = '/api/v1/products';
  static const analyze = '/api/v1/analyze/';
  static const scanUpload = '/api/v1/scan/upload';
  static const profile = '/api/v1/user/profile';
  static const history = '/api/v1/history/';
  static const alternatives = '/api/v1/alternatives';
  static const results = '/api/v1/results';
  static const reports = '/report';

  static String product(String barcode) =>
      '$products/${Uri.encodeComponent(barcode)}';
  static String result(String scanId) =>
      '$results/${Uri.encodeComponent(scanId)}';
  static String legalMetrologyConfirmation(String scanId) =>
      '/api/v1/scan/${Uri.encodeComponent(scanId)}/legal-metrology';
  static String historyItem(String scanId) =>
      '/api/v1/history/${Uri.encodeComponent(scanId)}';
  static String alternativesFor(String productId) =>
      '$alternatives/${Uri.encodeComponent(productId)}';
  static String report(String scanId) =>
      '$reports/${Uri.encodeComponent(scanId)}/pdf';
}
