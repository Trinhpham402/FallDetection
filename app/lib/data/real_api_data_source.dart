import 'dart:convert';
import 'package:http/http.dart' as http;
import '../models/prediction.dart';
import 'prediction_data_source.dart';

/// Read-only inference API. Never fall back to a random prediction.
class RealApiDataSource implements PredictionDataSource {
  final String baseUrl;
  final http.Client _client;
  RealApiDataSource({required this.baseUrl, http.Client? client})
      : _client = client ?? http.Client();
  @override
  String get displayName => 'AI · REPLAY/LIVE';
  @override
  Future<Prediction> fetchPrediction() async {
    if (baseUrl.trim().isEmpty) throw StateError('Thiếu API_BASE_URL');
    final base = baseUrl.replaceFirst(RegExp(r'/+$'), '');
    final r = await _client.get(Uri.parse('$base/api/prediction/latest'))
        .timeout(const Duration(seconds: 8));
    if (r.statusCode != 200) throw StateError('Chưa có dữ liệu AI mới (HTTP ${r.statusCode})');
    final raw = jsonDecode(utf8.decode(r.bodyBytes));
    if (raw is! Map<String, dynamic> || !const ['replay','live'].contains(raw['source'])) {
      throw const FormatException('Nguồn AI không hợp lệ');
    }
    return Prediction.fromJson(raw);
  }
}
