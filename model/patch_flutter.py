"""Guarded patch for the archived 15-Nov Telegram main.dart; keep existing features."""
import argparse,shutil,datetime
from pathlib import Path

def replace_once(s,old,new):
    if s.count(old)!=1: raise ValueError(f'Expected exactly one match; no files changed: {old[:100]!r}')
    return s.replace(old,new,1)

def transform(s):
    pairs=[
      ("import 'data/api_data_source.dart';","import 'data/api_data_source.dart';\nimport 'data/real_api_data_source.dart';"),
      ("dataSource: const bool.fromEnvironment('USE_API', defaultValue: false)","dataSource: const bool.fromEnvironment('USE_REAL_AI', defaultValue: false)\n            ? RealApiDataSource(baseUrl: const String.fromEnvironment('API_BASE_URL'))\n            : const bool.fromEnvironment('USE_API', defaultValue: false)"),
      ("bool get _isSimulated => _isLocalMock || _isApiMock;","bool get _isSimulated => _isLocalMock || _isApiMock;\n  bool get _isRealAi => widget.dataSource is RealApiDataSource;\n  bool get _isNetworkApi => _isApiMock || _isRealAi;\n  bool get _canPoll => _isSimulated || _isRealAi;"),
      ("if (!_isSimulated || _autoEnabled || _busy || _loadingHistory) return;","if (!_canPoll || _autoEnabled || _busy || _loadingHistory) return;"),
      ("final result = raw.copyWith(deviceId: _deviceId);","final result = _isRealAi ? raw : raw.copyWith(deviceId: _deviceId);"),
      ("final key = '${result.source}|${result.timestamp.toUtc().toIso8601String()}|${result.value}';\n      if (key == _lastAutoSampleKey) return;","final key = result.identity;"),
      ("      _lastAutoSampleKey = key;","      if (key == _lastAutoSampleKey) {\n        if (_latest == null || _autoError != null) {\n          setState(() {\n            _latest = result;\n            _autoError = null;\n            _lastAutoReceiveAt = DateTime.now();\n          });\n        }\n        return;\n      }\n      _lastAutoSampleKey = key;"),
      ("const SnackBar(\n            content: Text('CẢNH BÁO MÔ PHỎNG: nhận nhãn NGÃ (1) từ nguồn dữ liệu giả.'),","SnackBar(\n            content: Text(result.isMock ? 'CẢNH BÁO MÔ PHỎNG: nhận nhãn NGÃ (1).' : result.source == 'replay' ? 'CẢNH BÁO REPLAY: AI nhận diện ngã từ CSI đã thu.' : 'CẢNH BÁO LIVE THỬ NGHIỆM: AI nhận diện ngã từ CSI.'),"),
      ("return 'Đang nhận API MOCK';","return _isRealAi ? 'Đang nhận kết quả AI' : 'Đang nhận API MOCK';"),
      ("      case 'ai':\n        return 'AI (chưa xác minh tích hợp)';","      case 'ai':\n        return 'AI (chưa xác minh tích hợp)';\n      case 'replay':\n        return 'AI REPLAY — CSI đã thu';\n      case 'live':\n        return 'AI LIVE — thử nghiệm';"),
      ("if (_isSimulated) ...[\n        Card(","if (_canPoll) ...[\n        Card("),
      ("Text(_isApiMock ? 'Nhận dự đoán tự động từ Python API' :","Text(_isNetworkApi ? 'Nhận dự đoán tự động từ Python API' :"),
      ("      Card(\n        child: Padding(\n          padding: const EdgeInsets.all(16),\n          child: Column(\n            crossAxisAlignment: CrossAxisAlignment.stretch,\n            children: [\n              Text('Điều khiển demo'","      if (_isSimulated) Card(\n        child: Padding(\n          padding: const EdgeInsets.all(16),\n          child: Column(\n            crossAxisAlignment: CrossAxisAlignment.stretch,\n            children: [\n              Text('Điều khiển demo'"),
      ("const Text('DEMO ONLY · dữ liệu MOCK/API MOCK không phải AI thật. '\n          'Cảnh báo Telegram chỉ chạy khi đã nhập mã hợp lệ và Netlify Function hoạt động. Không dùng để giám sát an toàn thực tế.',","Text(_isRealAi ? 'AI thử nghiệm · REPLAY hoặc LIVE theo phiên thu. Chỉ giám sát khi app mở; chưa dùng để giám sát an toàn thực tế.' : 'DEMO ONLY · dữ liệu MOCK/API MOCK không phải AI thật. Cảnh báo Telegram chỉ chạy khi đã nhập mã hợp lệ và Netlify Function hoạt động. Không dùng để giám sát an toàn thực tế.',"),
    ]
    for old,new in pairs:s=replace_once(s,old,new)
    # exactly two original occurrences: manual & auto response
    old='if (_isApiMock) _apiEverResponded = true;'
    if s.count(old)!=2:raise ValueError('Unexpected network response code; no files changed')
    return s.replace(old,'if (_isNetworkApi) _apiEverResponded = true;')

def main():
    p=argparse.ArgumentParser();p.add_argument('flutter_project');p.add_argument('--apply',action='store_true');a=p.parse_args()
    root=Path(a.flutter_project);main=root/'lib/main.dart';new=root/'lib/data/real_api_data_source.dart';
    if new.exists():raise ValueError('New data source already exists; no files changed')
    if not (root/'pubspec.yaml').is_file():raise ValueError('Not a Flutter project')
    s=main.read_text(encoding='utf8');out=transform(s)
    if not a.apply:print('Compatible archived code patterns detected. No changes. Use --apply to proceed.');return
    backup=root/('backup_bai8_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f'));backup.mkdir()
    shutil.copy2(main,backup/'main.dart');new.write_text(Path(__file__).with_name(new.name).read_text(encoding='utf8'),encoding='utf8');main.write_text(out,encoding='utf8');print(f'Patched. Original main.dart: {backup}')
if __name__=='__main__':main()
