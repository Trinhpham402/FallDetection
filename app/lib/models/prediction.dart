/// Một kết quả dự đoán duy nhất, dùng cho cả dữ liệu MOCK và dữ liệu API.
/// Các trường mới đều có giá trị mặc định để đọc lịch sử Bài 4/5 trước đây.
class Prediction {
  final int value; // 0 = không ngã; 1 = ngã
  final DateTime timestamp;
  final double? confidence; // null nếu nguồn không cung cấp
  final String source; // mock, api_mock, ai (chỉ khi đã xác thực tích hợp)
  final String deviceId;
  final String verificationStatus; // unverified, confirmed, false_alarm
  final String? eventId;
  final String? videoUrl;

  Prediction({
    required this.value,
    required this.timestamp,
    required this.source,
    this.confidence,
    this.deviceId = 'ROOM-01',
    this.verificationStatus = 'unverified',
    this.eventId,
    this.videoUrl,
  }) {
    if (value != 0 && value != 1) {
      throw ArgumentError.value(value, 'value', 'Chỉ chấp nhận 0 hoặc 1');
    }
    if (confidence != null && (confidence! < 0 || confidence! > 1)) {
      throw ArgumentError.value(confidence, 'confidence', 'Phải từ 0 đến 1');
    }
    if (!const ['unverified', 'confirmed', 'false_alarm']
        .contains(verificationStatus)) {
      throw ArgumentError.value(verificationStatus, 'verificationStatus');
    }
  }

  bool get isFall => value == 1;
  bool get isMock => source == 'mock' || source == 'api_mock';
  String get label => isFall ? 'NGÃ' : 'KHÔNG NGÃ';
  String get identity => eventId ??
      '${timestamp.toUtc().microsecondsSinceEpoch}_${source}_$value';

  Prediction copyWith({String? deviceId, String? verificationStatus}) =>
      Prediction(
        value: value,
        timestamp: timestamp,
        source: source,
        confidence: confidence,
        deviceId: deviceId ?? this.deviceId,
        verificationStatus: verificationStatus ?? this.verificationStatus,
        eventId: eventId,
        videoUrl: videoUrl,
      );

  Map<String, dynamic> toJson() => {
        'prediction': value,
        'label': isFall ? 'fall' : 'normal',
        'timestamp': timestamp.toIso8601String(),
        'source': source,
        'device_id': deviceId,
        'verification_status': verificationStatus,
        if (eventId != null) 'event_id': eventId,
        if (videoUrl != null) 'video_url': videoUrl,
        if (confidence != null) 'confidence': confidence,
      };

  /// Đọc cả bản ghi cũ chưa có device_id và verification_status.
  /// Timestamp từ API bắt buộc; app không tự bịa thời gian phát hiện.
  factory Prediction.fromJson(
    Map<String, dynamic> json, {
    String fallbackSource = 'ai',
  }) {
    final dynamic raw = json['prediction'] ?? json['value'] ?? json['label'];
    final int parsedValue;
    if (raw == 0 || raw == false) {
      parsedValue = 0;
    } else if (raw == 1 || raw == true) {
      parsedValue = 1;
    } else if (raw is String) {
      final normalized = raw.trim().toLowerCase();
      if (normalized == 'normal' || normalized == '0' ||
          normalized == 'false' || normalized == 'không ngã') {
        parsedValue = 0;
      } else if (normalized == 'fall' || normalized == '1' ||
          normalized == 'true' || normalized == 'ngã') {
        parsedValue = 1;
      } else {
        throw const FormatException('Nhãn dự đoán không hợp lệ');
      }
    } else {
      throw const FormatException('Thiếu dự đoán 0/1 hoặc nhãn fall/normal');
    }

    final rawTime = json['timestamp'];
    if (rawTime is! String) {
      throw const FormatException('Thiếu timestamp');
    }
    final parsedTime = DateTime.tryParse(rawTime);
    if (parsedTime == null) {
      throw const FormatException('Timestamp không hợp lệ');
    }

    final rawConfidence = json['confidence'];
    if (rawConfidence != null && rawConfidence is! num) {
      throw const FormatException('Confidence phải là một số');
    }

    return Prediction(
      value: parsedValue,
      timestamp: parsedTime,
      source: json['source']?.toString() ?? fallbackSource,
      confidence: rawConfidence == null ? null : rawConfidence.toDouble(),
      deviceId: json['device_id']?.toString() ?? 'ROOM-01',
      verificationStatus:
          json['verification_status']?.toString() ?? 'unverified',
      eventId: json['event_id']?.toString(),
      videoUrl: json['video_url']?.toString(),
    );
  }
}
