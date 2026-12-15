import 'package:flutter_test/flutter_test.dart';
import 'package:wifi_fall_monitor/services/fall_transition_detector.dart';

void main() {
  test('Chuỗi 1,1,1 chỉ tạo một cảnh báo', () {
    final detector = FallTransitionDetector();
    expect(detector.observe(1), true);
    expect(detector.observe(1), false);
    expect(detector.observe(1), false);
  });

  test('Chỉ tạo cảnh báo mới sau khi đã nhận nhãn 0', () {
    final detector = FallTransitionDetector();
    expect(detector.observe(0), false);
    expect(detector.observe(1), true);
    expect(detector.observe(1), false);
    expect(detector.observe(0), false);
    expect(detector.observe(1), true);
  });

  test('Không chấp nhận dự đoán ngoài 0 hoặc 1', () {
    final detector = FallTransitionDetector();
    expect(() => detector.observe(2), throwsArgumentError);
  });
}
