import 'dart:math';

import '../models/prediction.dart';
import 'prediction_data_source.dart';

/// Chỉ file này được phép sinh dữ liệu ngẫu nhiên cho demo.
class MockDataSource implements PredictionDataSource {
  final Random _random = Random();

  @override
  String get displayName => 'MOCK DATA';

  @override
  Future<Prediction> fetchPrediction() async {
    return generateFixed(_random.nextInt(2));
  }

  /// Chỉ dùng khi trình diễn cố định 0 hoặc 1 trước hội đồng.
  Prediction generateFixed(int value) {
    return Prediction(
      value: value,
      timestamp: DateTime.now(),
      source: 'mock',
    );
  }
}
