import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:wifi_fall_monitor/data/api_data_source.dart';
import 'package:wifi_fall_monitor/data/mock_data_source.dart';
import 'package:wifi_fall_monitor/models/prediction.dart';

void main() {
  test('Mock cố định 0 phải trả về Không ngã, không có confidence', () {
    final result = MockDataSource().generateFixed(0);
    expect(result.value, 0);
    expect(result.isFall, false);
    expect(result.confidence, isNull);
    expect(result.isMock, true);
  });

  test('Mock cố định 1 phải trả về Ngã', () {
    final result = MockDataSource().generateFixed(1);
    expect(result.value, 1);
    expect(result.isFall, true);
  });

  test('Dữ liệu JSON của AI được đọc đúng', () {
    final result = Prediction.fromJson({
      'prediction': 1,
      'label': 'fall',
      'confidence': 0.94,
      'timestamp': '2026-11-06T10:30:00+07:00',
    });
    expect(result.value, 1);
    expect(result.confidence, 0.94);
    expect(result.isMock, false);
  });

  test('API mock duoc phan biet voi AI that', () async {
    final source = ApiDataSource(
      baseUrl: 'http://localhost:8000/',
      client: MockClient((request) async {
        expect(request.url.path, '/prediction');
        expect(request.url.queryParameters['value'], '1');
        return http.Response(jsonEncode({
          'prediction': 1,
          'label': 'fall',
          'timestamp': '2026-11-12T10:30:00+07:00',
          'source': 'api_mock',
        }), 200);
      }),
    );
    final result = await source.fetchFixedPrediction(1);
    expect(result.isFall, true);
    expect(result.isMock, true);
    expect(result.source, 'api_mock');
    expect(result.confidence, isNull);
  });

  test('Không nhận giá trị dự đoán sai', () {
    expect(
      () => Prediction(value: 5, timestamp: DateTime.now(), source: 'mock'),
      throwsArgumentError,
    );
  });
}
