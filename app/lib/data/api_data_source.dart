import 'dart:convert';

import 'package:http/http.dart' as http;

import '../models/prediction.dart';
import 'prediction_data_source.dart';

/// BAI 4: Goi API GIA tren mang noi bo (KHONG phai AI that).
/// Backend can tra JSON co prediction, timestamp va source='api_mock'.
class ApiDataSource implements PredictionDataSource {
  final String baseUrl;
  final http.Client _client;

  ApiDataSource({required this.baseUrl, http.Client? client})
      : _client = client ?? http.Client();

  @override
  String get displayName => 'API MOCK';

  @override
  Future<Prediction> fetchPrediction() => _fetch(null);

  /// Endpoint demo co dinh de thuyet trinh: GET /prediction?value=0|1.
  Future<Prediction> fetchFixedPrediction(int value) {
    if (value != 0 && value != 1) {
      throw ArgumentError.value(value, 'value', 'Chi chap nhan 0 hoac 1');
    }
    return _fetch(value);
  }

  Future<Prediction> _fetch(int? fixedValue) async {
    if (baseUrl.trim().isEmpty) {
      throw StateError('Thieu API_BASE_URL. Truyen qua --dart-define.');
    }
    final base = baseUrl.replaceFirst(RegExp(r'/+$'), '');
    final uri = Uri.parse('$base/prediction').replace(
      queryParameters: fixedValue == null ? null : {'value': '$fixedValue'},
    );
    final response = await _client.get(uri).timeout(const Duration(seconds: 8));
    if (response.statusCode != 200) {
      throw Exception('API tra ve HTTP ${response.statusCode}');
    }

    final dynamic decoded = jsonDecode(utf8.decode(response.bodyBytes));
    if (decoded is! Map<String, dynamic>) {
      throw const FormatException('API phai tra ve JSON object');
    }
    // Buoc nay la API gia. Khong de ten nguon thanh 'ai' khi chua co model.
    final result = Prediction.fromJson(decoded, fallbackSource: 'api_mock');
    if (result.source != 'api_mock') {
      throw const FormatException('API gia phai tra source=api_mock');
    }
    return result;
  }
}
