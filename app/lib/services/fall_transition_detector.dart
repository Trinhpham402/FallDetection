/// Chỉ phát cảnh báo khi nhãn chuyển từ KHÔNG NGÃ/khởi tạo sang NGÃ.
/// 1,1,1 -> đúng một cảnh báo. 1,0,1 -> hai sự kiện ngã khác nhau.
/// Đây là chống trùng lặp cơ bản, KHÔNG phải thuật toán AI lọc nhiễu.
class FallTransitionDetector {
  int? _previous;

  bool observe(int value) {
    if (value != 0 && value != 1) {
      throw ArgumentError.value(value, 'value', 'Chỉ chấp nhận 0 hoặc 1');
    }
    final shouldAlert = value == 1 && _previous != 1;
    _previous = value;
    return shouldAlert;
  }

  void reset() {
    _previous = null;
  }
}
