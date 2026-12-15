import 'dart:convert';

import 'package:shared_preferences/shared_preferences.dart';

import '../models/prediction.dart';

/// Lưu tối đa 100 sự kiện vào bộ nhớ của ứng dụng trên thiết bị.
/// Dữ liệu này không được đồng bộ qua máy khác.
class HistoryStorage {
  static const String _key = 'fall_monitor_history_v1';
  final SharedPreferencesAsync _prefs = SharedPreferencesAsync();

  Future<List<Prediction>> load() async {
    final raw = await _prefs.getString(_key);
    if (raw == null) return [];

    final dynamic decoded = jsonDecode(raw);
    if (decoded is! List) {
      throw const FormatException('Dữ liệu lịch sử không hợp lệ');
    }
    return decoded.map((item) {
      if (item is! Map) {
        throw const FormatException('Mục lịch sử không hợp lệ');
      }
      return Prediction.fromJson(
        Map<String, dynamic>.from(item),
        fallbackSource: 'mock',
      );
    }).toList();
  }

  Future<void> save(List<Prediction> events) async {
    final list = events.take(100).map((event) => event.toJson()).toList();
    await _prefs.setString(_key, jsonEncode(list));
  }
}
