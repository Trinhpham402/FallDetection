import '../models/prediction.dart';

/// Hợp đồng chung: nguồn dữ liệu nào cũng phải trả về một Prediction.
abstract class PredictionDataSource {
  Future<Prediction> fetchPrediction();
  String get displayName;
}
