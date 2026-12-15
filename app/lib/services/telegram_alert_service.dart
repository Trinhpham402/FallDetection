import 'dart:convert';

import 'package:http/http.dart' as http;

import '../models/prediction.dart';

/// Cloud demo relay: PIN is entered at runtime, bot token remains in Netlify.
/// Never place TELEGRAM_BOT_TOKEN in Flutter code, .env assets or dart-define.
class TelegramAlertService {
  static const String endpoint = String.fromEnvironment(
    'TELEGRAM_ALERT_URL',
    defaultValue: 'https://wifi-fall-monitor.netlify.app/.netlify/functions/fall-alert',
  );

  final http.Client _client;
  TelegramAlertService({http.Client? client}) : _client = client ?? http.Client();

  Future<String> sendFall({required Prediction prediction, required String pin}) async {
    if (!prediction.isFall || prediction.source != 'mock') {
      throw StateError('Chỉ gửi cảnh báo từ LOCAL MOCK trong kênh này.');
    }
    final uri = Uri.parse(endpoint);
    if (uri.scheme != 'https') {
      throw StateError('Endpoint cảnh báo phải sử dụng HTTPS.');
    }
    final response = await _client.post(
      uri,
      headers: {
        'Content-Type': 'application/json',
        'X-Demo-Pin': pin,
      },
      body: jsonEncode({
        'prediction': 1,
        'timestamp': prediction.timestamp.toUtc().toIso8601String(),
        'source': 'mock',
        'device_id': prediction.deviceId,
      }),
    ).timeout(const Duration(seconds: 12));
    Map<String, dynamic> data = {};
    try {
      final value = jsonDecode(utf8.decode(response.bodyBytes));
      if (value is Map<String, dynamic>) data = value;
    } catch (_) {
      // Keep HTTP errors generic when JSON cannot be parsed.
    }
    if (response.statusCode != 200 || data['ok'] != true) {
      final reason = data['error']?.toString() ?? 'HTTP ${response.statusCode}';
      throw StateError('Không gửi được Telegram: $reason');
    }
    return data['sent'] == true
        ? 'Đã gửi cảnh báo mô phỏng qua Telegram.'
        : 'Bỏ qua cảnh báo trùng trong khoảng giới hạn gửi.';
  }
}
