import 'package:flutter_test/flutter_test.dart';
import 'package:wifi_fall_monitor/models/prediction.dart';

void main() {
  test('Lịch sử cũ vẫn đọc được khi chưa có device và verification', () {
    final p = Prediction.fromJson({
      'prediction': 1,
      'timestamp': '2026-11-12T10:30:00+07:00',
      'source': 'api_mock',
    });
    expect(p.value, 1);
    expect(p.deviceId, 'ROOM-01');
    expect(p.verificationStatus, 'unverified');
    expect(p.isMock, isTrue);
    expect(p.confidence, isNull);
  });

  test('Gắn nhãn xác minh không làm đổi prediction hoặc timestamp', () {
    final original = Prediction(
      value: 1,
      timestamp: DateTime(2026, 11, 12, 10, 30),
      source: 'mock',
    );
    final verified = original.copyWith(verificationStatus: 'false_alarm');
    expect(original.verificationStatus, 'unverified');
    expect(verified.verificationStatus, 'false_alarm');
    expect(verified.value, original.value);
    expect(verified.timestamp, original.timestamp);
  });

  test('Trường metadata lưu và tải JSON không bị mất', () {
    final item = Prediction(
      value: 1,
      timestamp: DateTime.parse('2026-11-12T10:30:00+07:00'),
      source: 'api_mock',
      deviceId: 'ROOM-01',
      verificationStatus: 'confirmed',
      eventId: 'e-1',
    );
    final restored = Prediction.fromJson(item.toJson());
    expect(restored.deviceId, 'ROOM-01');
    expect(restored.verificationStatus, 'confirmed');
    expect(restored.eventId, 'e-1');
    expect(restored.source, 'api_mock');
  });
}
