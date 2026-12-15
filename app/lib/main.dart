import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart' show kIsWeb, defaultTargetPlatform, TargetPlatform;
import 'package:flutter/services.dart' show Clipboard, ClipboardData;
import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'dart:convert';
import 'package:shared_preferences/shared_preferences.dart';

import 'firebase_options.dart';
import 'services/fcm_alert_service.dart';

import 'data/mock_data_source.dart';
import 'data/api_data_source.dart';
import 'data/real_api_data_source.dart';
import 'data/prediction_data_source.dart';
import 'models/prediction.dart';
import 'storage/history_storage.dart';
import 'services/fall_transition_detector.dart';
import 'widgets/demo_video_player.dart';
import 'services/telegram_alert_service.dart';

// FCM notification payload and dashboard history are two different channels.
// Save the newest FCM fall on the Android device so reopening via the app icon
// can show the LAST RECORDED alert, even when the app was in the background.
// This is NOT shared Web/Android sync: Cloud Firestore is required for that.
const _lastFcmFallKey = 'wifi_fall_monitor_last_fcm_fall_v2';
const _fcmInboxPrefix = 'wifi_fall_monitor_fcm_inbox_v1_';

Prediction? _fallFromFcm(RemoteMessage message) {
  final data = message.data;
  if (data['type'] != 'fall_alert') return null;
  final source = data['source'];
  if (source != 'replay' && source != 'live') return null;
  final time = DateTime.tryParse(data['timestamp'] ?? '');
  if (time == null) return null;
  final prob = double.tryParse(data['fall_probability'] ?? '');
  final id = data['event_id'] ?? data['delivery_id'] ?? message.messageId;
  try {
    return Prediction(
      value: 1,
      timestamp: time,
      source: source!,
      deviceId: data['device_id'] ?? 'ROOM-01',
      eventId: id,
      confidence: prob,
    );
  } catch (_) {
    return null;
  }
}

Future<void> _rememberFcmFall(RemoteMessage message) async {
  final event = _fallFromFcm(message);
  if (event == null) return;
  try {
    final prefs = SharedPreferencesAsync();
    final inboxKey = '$_fcmInboxPrefix${Uri.encodeComponent(event.identity)}';
    await prefs.setString(inboxKey, jsonEncode(event.toJson()));
    final old = await prefs.getString(_lastFcmFallKey);
    if (old != null) {
      try {
        final existing = Prediction.fromJson(
          Map<String, dynamic>.from(jsonDecode(old) as Map),
        );
        if (existing.timestamp.isAfter(event.timestamp)) return;
      } catch (_) { /* Corrupt old record: replace it. */ }
    }
    await prefs.setString(_lastFcmFallKey, jsonEncode(event.toJson()));
  } catch (error) {
    debugPrint('Cannot persist FCM fall locally: $error');
  }
}

// Android: callback must remain top-level for background FCM data messages.
// System notification payloads are displayed by Android without running UI.
@pragma('vm:entry-point')
Future<void> _fcmBackgroundHandler(RemoteMessage message) async {
  await Firebase.initializeApp(options: DefaultFirebaseOptions.currentPlatform);
  await _rememberFcmFall(message);
  // No Telegram/Zalo messages are sent from the Android background isolate.
}

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  try {
    await Firebase.initializeApp(options: DefaultFirebaseOptions.currentPlatform);
    if (!kIsWeb && defaultTargetPlatform == TargetPlatform.android) {
      FirebaseMessaging.onBackgroundMessage(_fcmBackgroundHandler);
    }
  } catch (error) {
    // Preserve the existing REPLAY/MOCK app even if Firebase is unavailable.
    debugPrint('Firebase initialization unavailable: $error');
  }
  runApp(const FallMonitorApp());
}

class FallMonitorApp extends StatelessWidget {
  const FallMonitorApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      debugShowCheckedModeBanner: false,
      title: 'WiFi Fall Monitor - PTIT',
      theme: ThemeData(
        useMaterial3: true,
        colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xFF2563EB)).copyWith(primary: const Color(0xFF2164C5), surface: Colors.white),
        scaffoldBackgroundColor: const Color(0xFFE6EFFA),
        splashFactory: InkRipple.splashFactory,
        cardTheme: CardThemeData(
          color: const Color(0xFFF5F9FF), surfaceTintColor: Colors.transparent,
          shadowColor: const Color(0x33406491), elevation: 3, margin: const EdgeInsets.only(bottom: 12),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16),
            side: const BorderSide(color: Color(0xFFE0E7F0))),
        ),
        filledButtonTheme: FilledButtonThemeData(style: FilledButton.styleFrom(
          backgroundColor: const Color(0xFF0868C8), foregroundColor: Colors.white,
          elevation: 3, shadowColor: const Color(0x66316EBA),
          textStyle: const TextStyle(fontWeight: FontWeight.w700, fontSize: 15),
          minimumSize: const Size(96, 52),
          padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 14),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
        )),
        outlinedButtonTheme: OutlinedButtonThemeData(style: OutlinedButton.styleFrom(
          foregroundColor: const Color(0xFF0759AE), backgroundColor: const Color(0xFFE2EEFF),
          textStyle: const TextStyle(fontWeight: FontWeight.w700), minimumSize: const Size(88, 50),
          padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 12),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
          side: const BorderSide(color: Color(0xFFB7CBE6)),
        )),
        textButtonTheme: TextButtonThemeData(style: TextButton.styleFrom(
          foregroundColor: const Color(0xFF0759AE),
          backgroundColor: const Color(0xFFD4E7FF),
          minimumSize: const Size(88, 48),
          textStyle: const TextStyle(fontWeight: FontWeight.w700),
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
        )),
        inputDecorationTheme: InputDecorationTheme(
          filled: true, fillColor: const Color(0xFFEDF4FE),
          border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
          enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12),
            borderSide: const BorderSide(color: Color(0xFFD7E2F0))),
        ),
      ),
      home: HomePage(
        dataSource: const bool.fromEnvironment('USE_REAL_AI', defaultValue: false)
            ? RealApiDataSource(baseUrl: const String.fromEnvironment('API_BASE_URL'))
            : const bool.fromEnvironment('USE_API', defaultValue: false)
            ? ApiDataSource(
                baseUrl: const String.fromEnvironment('API_BASE_URL'),
              )
            : MockDataSource(),
      ),
    );
  }
}

class HomePage extends StatefulWidget {
  final PredictionDataSource dataSource;

  const HomePage({super.key, required this.dataSource});

  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> with WidgetsBindingObserver {
  final HistoryStorage _storage = HistoryStorage();
  // Local verification only; backend notification senders remain independent.
  Future<void> _saveTail = Future<void>.value();

  bool _sameEvent(Prediction a, Prediction b) =>
      a.source == b.source && a.deviceId == b.deviceId && a.value == b.value &&
      (a.identity == b.identity || a.timestamp.isAtSameMomentAs(b.timestamp));

  bool _addFall(Prediction event) {
    if (!event.isFall || _history.any((p) => _sameEvent(p, event))) return false;
    _history = [..._history, event]..sort((a, b) => b.timestamp.compareTo(a.timestamp));
    if (_history.length > 100) _history = _history.take(100).toList();
    return true;
  }

  Future<void> _saveHistory() {
    final snapshot = List<Prediction>.of(_history);
    final write = _saveTail.then((_) => _storage.save(snapshot));
    _saveTail = write.then<void>((_) {}, onError: (Object e, StackTrace st) {});
    return write;
  }

  Future<void> _restoreFcmInbox() async {
    if (kIsWeb || _loadingHistory) return;
    try {
      final prefs = SharedPreferencesAsync();
      final keys = (await prefs.getKeys()).where((key) => key.startsWith(_fcmInboxPrefix)).toList();
      final recovered = <Prediction>[];
      final processed = <String>[];
      for (final key in [...keys, _lastFcmFallKey]) {
        final raw = await prefs.getString(key);
        if (raw == null) continue;
        try {
          final event = Prediction.fromJson(Map<String, dynamic>.from(jsonDecode(raw) as Map));
          if (event.isFall && (event.source == 'live' || event.source == 'replay')) {
            recovered.add(event);
            processed.add(key);
          }
        } catch (error) { debugPrint('Invalid FCM inbox record: $error'); }
      }
      if (!mounted) return;
      setState(() {
        for (final event in recovered) { _addFall(event); }
      });
      // Remove inbox entries only after local history has been persisted.
      await _saveHistory();
      for (final key in processed) { await prefs.remove(key); }
    } catch (error) {
      debugPrint('Cannot restore FCM inbox: $error');
    }
  }

  List<Prediction> get _pendingFalls => _history.where((p) =>
      p.isFall && p.verificationStatus == 'unverified' &&
      (_isSimulated ? p.isMock : !p.isMock)).toList();

  static const String _deviceId = String.fromEnvironment(
    'DEVICE_ID', defaultValue: 'ROOM-01');
  static const String _deviceName = String.fromEnvironment(
    'DEVICE_NAME', defaultValue: 'Phòng giám sát 01');

  List<Prediction> _history = [];
  Prediction? _latest; // Không tự khẳng định an toàn khi chưa có dữ liệu mới
  int _selectedTab = 0;
  bool _bulkSaving = false;
  final Set<String> _selectedFallKeys = <String>{};

  String _fallKey(Prediction p) => jsonEncode([
    p.source, p.deviceId, p.value, p.identity,
    p.timestamp.toUtc().microsecondsSinceEpoch,
  ]);

  List<Prediction> get _unverifiedFalls => _history.where((p) =>
      p.isFall && p.verificationStatus == 'unverified').toList();

  Future<void> _verifyBatch(List<Prediction> candidates) async {
    if (_bulkSaving || candidates.isEmpty) return;
    // Freeze the selection before opening the dialog. New events are excluded.
    final keys = candidates.where((p) => p.verificationStatus == 'unverified')
        .map(_fallKey).toSet();
    if (keys.isEmpty) return;
    String? choice;
    final status = await showDialog<String>(context: context, builder: (ctx) =>
      StatefulBuilder(builder: (ctx, update) => AlertDialog(
        title: Text('Xác minh ${keys.length} sự kiện'),
        content: SingleChildScrollView(child: Column(mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Text('Chỉ xác minh những sự kiện bạn đã kiểm tra. Kết quả áp dụng cho toàn bộ nhóm đã chọn.'),
            const SizedBox(height: 12),
            for (final option in const {'confirmed': 'Cảnh báo đúng — Có té ngã',
                'false_alarm': 'Cảnh báo sai — Không té ngã'}.entries)
              ChoiceChip(label: Text(option.value), selected: choice == option.key,
                onSelected: (v) => update(() => choice = v ? option.key : null)),
            const SizedBox(height: 8),
            const Text('Lịch sử vẫn được giữ. Sự kiện mới phát sinh không thuộc nhóm này.'),
          ])),
        actions: [TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Hủy')),
          FilledButton(onPressed: choice == null ? null : () => Navigator.pop(ctx, choice),
            child: const Text('Xác nhận'))],
      )));
    if (!mounted || status == null || _bulkSaving) return;
    final targets = _unverifiedFalls.where((p) => keys.contains(_fallKey(p))).toList();
    if (targets.isEmpty) return;
    final targetKeys = targets.map(_fallKey).toSet();
    setState(() {
      _bulkSaving = true;
      _history = _history.map((p) => targetKeys.contains(_fallKey(p))
          ? p.copyWith(verificationStatus: status) : p).toList();
    });
    try {
      await _saveHistory();
      if (!mounted) return;
      setState(() => _selectedFallKeys.removeAll(targetKeys));
      _showMessage('Đã xác minh ${targets.length} sự kiện');
    } catch (error) {
      if (!mounted) return;
      // Restore only affected records; never replace newly received history.
      setState(() => _history = _history.map((p) => targetKeys.contains(_fallKey(p))
          ? p.copyWith(verificationStatus: 'unverified') : p).toList());
      try { await _saveHistory(); } catch (e) { debugPrint('History rollback: $e'); }
      if (mounted) _showMessage('Không lưu được xác minh: $error');
    } finally {
      if (mounted) setState(() => _bulkSaving = false);
    }
  }

  bool _busy = false;
  bool _loadingHistory = true;

  // BÀI 5: đọc API theo chu kỳ khi app ở tiền cảnh; KHÔNG giám sát nền.
  static const _pollInterval = Duration(seconds: 5);
  Timer? _pollTimer;
  bool _autoEnabled = false;
  bool _autoBusy = false;
  String? _autoError;
  DateTime? _lastAutoReceiveAt;
  bool _apiEverResponded = false;
  String? _lastAutoSampleKey;
  int _autoSessionId = 0;
  final FallTransitionDetector _fallDetector = FallTransitionDetector();
  // Firebase push is independent of polling localhost and works on Android.
  final FcmAlertService _fcm = FcmAlertService();
  StreamSubscription<RemoteMessage>? _pushForegroundSub;
  StreamSubscription<RemoteMessage>? _pushOpenedSub;
  StreamSubscription<String>? _pushTokenSub;
  String? _pushToken;
  String _pushStatus = 'Chưa cấu hình thông báo đẩy.';
  String? _lastPushSummary;
  bool _pushInitialized = false;

  // Chỉ là phiên demo tài khoản ở UI; không có xác thực hay quyền truy cập thật.
  final TextEditingController _demoUsername = TextEditingController();
  final TextEditingController _demoCode = TextEditingController();
  String? _demoCurrentUser;

  // Telegram relay cho MOCK cục bộ (Web + Android). Không lưu mã vào disk.
  final TextEditingController _telegramPinInput = TextEditingController();
  bool _showTelegramPin = false;
  final TelegramAlertService _telegramRelay = TelegramAlertService();
  String? _telegramDemoPin;
  String _telegramStatus = 'Chưa bật gửi Telegram từ MOCK.';
  DateTime? _lastTelegramAttemptAt;


  bool get _isLocalMock => widget.dataSource is MockDataSource;
  bool get _isApiMock => widget.dataSource is ApiDataSource;
  bool get _isSimulated => _isLocalMock || _isApiMock;
  bool get _isRealAi => widget.dataSource is RealApiDataSource;
  bool get _isNetworkApi => _isApiMock || _isRealAi;
  bool get _canPoll => _isSimulated || _isRealAi;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _loadHistory();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) unawaited(_restoreFcmInbox());
    if ((state == AppLifecycleState.hidden ||
         state == AppLifecycleState.paused ||
         state == AppLifecycleState.detached) && _autoEnabled) {
      _stopAutomatic(message: 'Đã dừng khi app vào nền. Bấm Bắt đầu để chạy lại.');
    }
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    _pushForegroundSub?.cancel();
    _pushOpenedSub?.cancel();
    _pushTokenSub?.cancel();
    _demoUsername.dispose();
    _demoCode.dispose();
    _telegramPinInput.dispose();
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  Future<void> _loadHistory() async {
    try {
      final items = await _storage.load();
      if (!mounted) return;
      setState(() {
        _history = [];
        // Keep verified copy if old push/poll records describe the same event.
        for (final item in items.where((p) => p.verificationStatus != 'unverified')) { _addFall(item); }
        for (final item in items) { _addFall(item); }
      });
    } catch (error) {
      if (!mounted) return;
      _showMessage('Không đọc được lịch sử: $error');
    } finally {
      if (mounted) {
        setState(() => _loadingHistory = false);
        await _restoreFcmInbox();
        if (mounted) unawaited(_initializePush());
      }
    }
  }

  Future<void> _initializePush() async {
    if (_pushInitialized) return;
    _pushInitialized = true;
    if (kIsWeb || defaultTargetPlatform != TargetPlatform.android) {
      if (mounted) setState(() => _pushStatus =
          'FCM đang chỉ cấu hình cho Android; Web Push là bước riêng.');
      return;
    }
    if (Firebase.apps.isEmpty) {
      if (mounted) setState(() => _pushStatus =
          'Firebase chưa khởi tạo. Kiểm tra google-services.json.');
      return;
    }
    try {
      final settings = await _fcm.requestNotificationPermission();
      _pushForegroundSub = FirebaseMessaging.onMessage.listen(
        (message) => unawaited(_receivePush(message, opened: false)),
      );
      _pushOpenedSub = FirebaseMessaging.onMessageOpenedApp.listen(
        (message) => unawaited(_receivePush(message, opened: true)),
      );
      _pushTokenSub = FirebaseMessaging.instance.onTokenRefresh.listen((token) {
        if (mounted) setState(() => _pushToken = token);
      });
      final token = await _fcm.getRegistrationToken();
      if (!mounted) return;
      setState(() {
        _pushToken = token;
        _pushStatus = token == null
            ? 'Chưa nhận được mã thiết bị FCM; kiểm tra kết nối Google Play Services.'
            : 'FCM đã đăng ký trên thiết bị. Quyền thông báo: ${settings.authorizationStatus.name}.';
      });
      // If the user taps a push while the app was completely closed.
      final initialMessage = await FirebaseMessaging.instance.getInitialMessage();
      if (initialMessage != null) {
        await _receivePush(initialMessage, opened: true);
      }
    } catch (error) {
      if (mounted) setState(() => _pushStatus = 'Không khởi tạo FCM: $error');
    }
  }

  Future<void> _receivePush(RemoteMessage message, {required bool opened}) async {
    if (!mounted || message.data['type'] != 'fall_alert') return;
    final event = _fallFromFcm(message);
    if (event == null) return;
    final summary = event.source == 'replay'
        ? 'DEMO/REPLAY: AI phát hiện ngã từ CSI đã thu.'
        : 'LIVE: AI phát hiện dấu hiệu té ngã.';
    bool added = false;
    setState(() {
      _lastPushSummary = '$summary ${_formatTime(event.timestamp)}';
      added = _addFall(event);
      if (opened) _selectedTab = 1;
    });
    if (added) {
      try { await _saveHistory(); }
      catch (error) {
        // Retain an inbox entry for recovery if local history write fails.
        await _rememberFcmFall(message);
        if (mounted) _showMessage('Đã nhận push nhưng không lưu được lịch sử: $error');
      }
    }
    if (!added && !opened) return;
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
      content: Text(summary),
      backgroundColor: Colors.red.shade700,
      duration: const Duration(seconds: 6),
    ));
  }

  void _showMessage(String message) {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(message)),
    );
  }

  Future<void> _sendMockTelegram(Prediction event) async {
    if (!_isLocalMock || !event.isFall) return;
    final pin = _telegramDemoPin;
    if (pin == null || pin.isEmpty) {
      // Không tự động gửi nếu chủ app chưa nhập mã kích hoạt.
      return;
    }
    final now = DateTime.now();
    if (_lastTelegramAttemptAt != null &&
        now.difference(_lastTelegramAttemptAt!) < const Duration(seconds: 60)) {
      return;
    }
    _lastTelegramAttemptAt = now;
    try {
      final message = await _telegramRelay.sendFall(prediction: event, pin: pin);
      if (mounted) setState(() => _telegramStatus = message);
    } catch (error) {
      if (mounted) {
        setState(() => _telegramStatus = 'Gửi Telegram thất bại. Kiểm tra mã và Netlify Function.');
        _showMessage('Cảnh báo trong app vẫn hoạt động. Lỗi Telegram: $error');
      }
    }
  }

  Future<void> _runPrediction({int? forcedValue}) async {
    if (_busy || _loadingHistory || _autoEnabled) return;
    setState(() => _busy = true);

    try {
      final Prediction result;
      if (forcedValue != null) {
        if (widget.dataSource is MockDataSource) {
          result = (widget.dataSource as MockDataSource)
              .generateFixed(forcedValue);
        } else if (widget.dataSource is ApiDataSource) {
          result = await (widget.dataSource as ApiDataSource)
              .fetchFixedPrediction(forcedValue);
        } else {
          throw StateError('Nguồn dữ liệu không hỗ trợ mô phỏng cố định');
        }
      } else {
        result = await widget.dataSource.fetchPrediction();
      }
      if (!mounted) return;
      final item = result.copyWith(deviceId: _deviceId);

      setState(() {
        _latest = item;
        if (_isNetworkApi) _apiEverResponded = true;
        _autoError = null;
        _lastAutoReceiveAt = DateTime.now();
        _addFall(item);
      });

      try {
        await _saveHistory();
      } catch (error) {
        if (mounted) {
          _showMessage('Đã hiển thị kết quả, nhưng chưa lưu được: $error');
        }
      }
      if (!mounted) return;

      if (item.isFall) {
        unawaited(_sendMockTelegram(item));
        await showDialog<void>(
          context: context,
          builder: (context) => AlertDialog(
            icon: const Icon(Icons.warning_amber_rounded,
                color: Colors.red, size: 44),
            title: const Text('PHÁT HIỆN TÉ NGÃ'),
            content: Text(
              'Kết quả: 1 = NGÃ\n'
              'Thời gian: ${_formatTime(item.timestamp)}\n\n'
              '${item.isMock ? 'ĐÂY LÀ DỮ LIỆU MÔ PHỎNG.' : 'Kết quả từ nguồn dữ liệu tích hợp.'}',
            ),
            actions: [
              FilledButton(
                onPressed: () => Navigator.of(context).pop(),
                child: const Text('Đã hiểu'),
              ),
            ],
          ),
        );
      }
    } catch (error) {
      if (mounted) {
        if (_isApiMock) {
          setState(() {
            _latest = null;
            _autoError = 'Không nhận được kết quả mới từ API';
          });
        }
        _showMessage('Không lấy được dự đoán: $error');
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  // Tự động hoạt động với cả MOCK DATA (web) và API MOCK (Android); không chạy nền.
  void _startAutomatic() {
    if (!_canPoll || _autoEnabled || _busy || _loadingHistory) return;
    _pollTimer?.cancel();
    _fallDetector.reset();
    _lastAutoSampleKey = null;
    final session = ++_autoSessionId;
    setState(() {
      _autoEnabled = true;
      _autoError = null;
      _lastAutoReceiveAt = null;
      _latest = null;
    });
    // Lấy ngay một lần, sau đó mới theo chu kỳ 5 giây.
    unawaited(_pollAutomatic(session));
    _pollTimer = Timer.periodic(
      _pollInterval,
      (_) => unawaited(_pollAutomatic(session)),
    );
  }

  void _stopAutomatic({String? message}) {
    ++_autoSessionId; // Bỏ qua phản hồi HTTP của phiên đã dừng.
    _pollTimer?.cancel();
    _pollTimer = null;
    if (!mounted) return;
    setState(() {
      _autoEnabled = false;
      _latest = null; // Tránh hiển thị nhãn an toàn đã cũ.
      _autoError = message;
    });
  }

  Future<void> _pollAutomatic(int session) async {
    // Không cho phép các lần lấy dự đoán chồng lên nhau.
    if (!_autoEnabled || _autoBusy || _busy || _loadingHistory) return;
    _autoBusy = true;
    try {
      final raw = await widget.dataSource.fetchPrediction();
      if (!mounted || !_autoEnabled || session != _autoSessionId) return;
      final result = _isRealAi ? raw : raw.copyWith(deviceId: _deviceId);

      // Trong tương lai backend /latest có thể trả cùng một mẫu nhiều lần.
      final key = result.identity;

      // Không dùng dữ liệu cũ để khẳng định trạng thái hiện tại.
      final age = DateTime.now().difference(result.timestamp);
      if (age > const Duration(seconds: 60) ||
          age < const Duration(seconds: -60)) {
        throw StateError('Timestamp quá cũ hoặc đồng hồ các thiết bị bị lệch');
      }

      if (key == _lastAutoSampleKey) {
        if (_latest == null || _autoError != null) {
          setState(() {
            _latest = result;
            _autoError = null;
            _lastAutoReceiveAt = DateTime.now();
          });
        }
        return;
      }
      _lastAutoSampleKey = key;
      final shouldAlert = _fallDetector.observe(result.value);
      bool added = false;
      setState(() {
        _latest = result;
        _lastAutoReceiveAt = DateTime.now();
        if (_isNetworkApi) _apiEverResponded = true;
        _autoError = null;
        if (shouldAlert) added = _addFall(result);
      });
      if (added) {
        try {
          await _saveHistory();
        } catch (error) {
          if (mounted && session == _autoSessionId) {
            _showMessage('Chưa lưu được lịch sử: $error');
          }
        }
      }
      if (!mounted || !_autoEnabled || session != _autoSessionId) return;
      if (shouldAlert) {
        unawaited(_sendMockTelegram(result));
        ScaffoldMessenger.of(context).hideCurrentSnackBar();
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(result.isMock ? 'CẢNH BÁO MÔ PHỎNG: nhận nhãn NGÃ (1).' : result.source == 'replay' ? 'CẢNH BÁO REPLAY: AI nhận diện ngã từ CSI đã thu.' : 'CẢNH BÁO LIVE THỬ NGHIỆM: AI nhận diện ngã từ CSI.'),
            backgroundColor: Colors.red,
            duration: Duration(seconds: 4),
          ),
        );
      }
    } catch (error) {
      if (mounted && _autoEnabled && session == _autoSessionId) {
        setState(() {
          _latest = null;
          _autoError = 'Không lấy được dự đoán mới: $error';
        });
      }
    } finally {
      _autoBusy = false;
    }
  }

  String _formatTime(DateTime time) {
    final local = time.toLocal();
    String two(int n) => n.toString().padLeft(2, '0');
    return '${two(local.hour)}:${two(local.minute)}:${two(local.second)} '
        '${two(local.day)}/${two(local.month)}/${local.year}';
  }

  String get _connectionLabel {
    if (_isLocalMock) {
      return _autoEnabled ? 'AUTO MOCK đang chạy' : 'MOCK cục bộ sẵn sàng';
    }
    if (_autoError != null) return 'Mất kết nối / dữ liệu không hợp lệ';
    if (_autoEnabled && _lastAutoReceiveAt != null) {
      return _isRealAi ? 'Đang nhận kết quả AI' : 'Đang nhận API MOCK';
    }
    return _apiEverResponded
        ? 'API từng phản hồi · hiện chưa giám sát'
        : 'Chưa kiểm tra kết nối API';
  }

  String _sourceLabel(Prediction p) {
    switch (p.source) {
      case 'mock':
        return 'MOCK';
      case 'api_mock':
        return 'API MOCK';
      case 'ai':
        return 'AI (chưa xác minh tích hợp)';
      case 'replay':
        return 'AI REPLAY — CSI đã thu';
      case 'live':
        return 'AI LIVE — thử nghiệm';
      default:
        return p.source.toUpperCase();
    }
  }

  String _verificationLabel(Prediction p) {
    switch (p.verificationStatus) {
      case 'confirmed':
        return 'Đã xác minh: đúng';
      case 'false_alarm':
        return 'Đã xác minh: cảnh báo sai';
      default:
        return 'Chưa xác minh';
    }
  }

  Future<void> _markVerification(Prediction original, String status) async {
    if (_bulkSaving) return;
    final index = _history.indexWhere((p) => _sameEvent(p, original));
    if (index == -1) return;
    final changed = _history[index].copyWith(verificationStatus: status);
    setState(() {
      _history[index] = changed;
    });
    try {
      await _saveHistory();
      if (mounted) _showMessage('Đã lưu: ${_verificationLabel(changed)}');
    } catch (error) {
      if (!mounted) return;
      _showMessage('Không lưu được xác minh: $error');
    }
  }

  void _showDemoVideo({Prediction? event}) {
    showDialog<void>(
      context: context,
      builder: (dialogContext) => Dialog(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 720),
          child: SingleChildScrollView(
            child: Padding(
              padding: const EdgeInsets.all(14),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(event == null ? 'Video minh họa' :
                    'Video minh họa khi xem sự kiện',
                    style: Theme.of(context).textTheme.titleMedium),
                  if (event != null) ...[
                    const SizedBox(height: 4),
                    Text('Sự kiện: ${_formatTime(event.timestamp)} · ${event.deviceId}',
                      style: const TextStyle(color: Colors.black54)),
                  ],
                  const SizedBox(height: 10),
                  const DemoVideoPlayer(),
                  const SizedBox(height: 8),
                  const Text('Video này chỉ minh họa một tình huống giả lập, '
                    'không phải đoạn quay lại sự kiện đã chọn.',
                    style: TextStyle(color: Colors.deepOrange, fontSize: 12)),
                  Align(
                    alignment: Alignment.centerRight,
                    child: TextButton(
                      onPressed: () => Navigator.of(dialogContext).pop(),
                      child: const Text('Đóng'),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  void _openEvent(Prediction event) {
    showDialog<void>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text(event.isFall ? 'Chi tiết sự kiện ngã' : 'Chi tiết dự đoán'),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('Kết quả: ${event.label} (${event.value})'),
              const SizedBox(height: 8),
              Text('Thời gian: ${_formatTime(event.timestamp)}'),
              Text('Nguồn: ${_sourceLabel(event)}'),
              Text('Thiết bị: ${event.deviceId}'),
              Text('Xác minh: ${_verificationLabel(event)}'),
              if (event.confidence != null)
                Text('Confidence: ${(event.confidence! * 100).toStringAsFixed(1)}%'),
              const SizedBox(height: 12),
              const Text(
                'Video mẫu không phải đoạn ghi hình của sự kiện. Kết quả MOCK không chứng minh đã xảy ra té ngã.',
                style: TextStyle(fontSize: 12),
              ),
            ],
          ),
        ),
        actions: [
          if (event.isFall)
            TextButton.icon(
              onPressed: () {
                Navigator.of(dialogContext).pop();
                _showDemoVideo(event: event);
              },
              icon: const Icon(Icons.play_circle_outline),
              label: const Text('Video mẫu'),
            ),
          if (event.isFall)
            TextButton(
              onPressed: () {
                Navigator.of(dialogContext).pop();
                _markVerification(event, 'confirmed');
              },
              child: const Text('Cảnh báo đúng'),
            ),
          if (event.isFall)
            TextButton(
              onPressed: () {
                Navigator.of(dialogContext).pop();
                _markVerification(event, 'false_alarm');
              },
              child: const Text('Cảnh báo sai'),
            ),
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(),
            child: const Text('Đóng'),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    const tabs = [0, 1, 4];
    const labels = ['Giám sát', 'Lịch sử té ngã', 'Cài đặt'];
    final webLabels = [_hasFreshLive ? 'Giám sát LIVE' : 'Giám sát', 'Lịch sử té ngã', 'Cài đặt'];
    const icons = [Icons.home_rounded, Icons.history_rounded, Icons.settings_outlined];
    final visibleTab = _selectedTab == 2 ? 1 : _selectedTab;
    final active = tabs.contains(visibleTab) ? tabs.indexOf(visibleTab) : 0;
    final wide = MediaQuery.sizeOf(context).width >= 860;
    return Scaffold(
      appBar: wide ? null : AppBar(
        backgroundColor: const Color(0xFF07477F), foregroundColor: Colors.white,
        title: const Row(children: [_WifiFallLogo(size: 34),
          SizedBox(width: 10), Expanded(child: Text('WiFi Fall Monitor',
            style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold)))]),
      ),
      body: Container(
        decoration: const BoxDecoration(gradient: LinearGradient(
          begin: Alignment.topLeft, end: Alignment.bottomRight,
          colors: [Color(0xFFF0F3FC), Color(0xFFE5EDF8), Color(0xFFEAF2FB)])),
        child: SafeArea(child: wide ? Row(children: [
        Container(width: (MediaQuery.sizeOf(context).width * .21).clamp(210.0, 300.0).toDouble(), decoration: const BoxDecoration(gradient: LinearGradient(
          begin: Alignment.topLeft, end: Alignment.bottomRight,
          colors: [Color(0xFF0D5085), Color(0xFF073765), Color(0xFF0A386B)])),
          child: Stack(children: [
            const Positioned(left: 0, right: 0, bottom: 0, height: 145, child: CustomPaint(painter: _SidebarWaves())),
            Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            const Padding(padding: EdgeInsets.fromLTRB(24, 40, 16, 44),
              child: Row(children: [_WifiFallLogo(size: 58),
                SizedBox(width: 12), Expanded(child: Text('WiFi\nFall Monitor',
                  style: TextStyle(color: Colors.white, fontSize: 23, height: 1.1,
                    fontWeight: FontWeight.w800)))])),
            for (var i = 0; i < tabs.length; i++)
              Padding(padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
                child: Material(color: i == active ? const Color(0xFF3188DF) : const Color(0x18000000),
                  elevation: i == active ? 3 : 0, shadowColor: const Color(0x66031F40),
                  borderRadius: BorderRadius.circular(12), child: InkWell(
                    borderRadius: BorderRadius.circular(12),
                    onTap: () => setState(() => _selectedTab = tabs[i]),
                    child: Padding(padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 19),
                      child: Row(children: [Icon(icons[i], color: Colors.white, size: 25),
                        const SizedBox(width: 14), Expanded(child: Text(webLabels[i],
                          style: TextStyle(color: Colors.white, fontSize: 17,
                            fontWeight: i == active ? FontWeight.w600 : FontWeight.w400)))]))))),
            const Spacer(),
          ])])),
        Expanded(child: _selectedContent()),
      ]) : _selectedContent())),
      bottomNavigationBar: wide ? null : NavigationBar(
        height: 76, backgroundColor: const Color(0xFFEFF5FF),
        elevation: 4, shadowColor: const Color(0x33254D80),
        indicatorColor: const Color(0xFFB9D9FF), surfaceTintColor: Colors.transparent,
        selectedIndex: active, labelBehavior: NavigationDestinationLabelBehavior.alwaysShow,
        onDestinationSelected: (i) => setState(() => _selectedTab = tabs[i]),
        destinations: [for (var i = 0; i < tabs.length; i++)
          NavigationDestination(icon: Icon(icons[i]), label: labels[i])]),
    );
  }

  Widget _selectedContent() {
    switch (_selectedTab) {
      case 1:
        return _buildAlerts();
      case 2:
        return _buildAlerts();
      case 3:
        return _buildCamera();
      case 4:
        return _buildAccount();
      default:
        return _buildDashboard();
    }
  }

  Widget _page(List<Widget> children, {double maxWidth = 1120}) => Center(
        child: ConstrainedBox(
          constraints: BoxConstraints(maxWidth: maxWidth),
          child: ListView(
            padding: EdgeInsets.fromLTRB(MediaQuery.sizeOf(context).width >= 860 ? 24 : 16, 22, MediaQuery.sizeOf(context).width >= 860 ? 24 : 16, 28),
            children: children,
          ),
        ),
      );

  Widget _sectionTitle(String title, {String? subtitle}) => Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(title, style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                fontWeight: FontWeight.bold, color: const Color(0xFF17243B))),
            if (subtitle != null) ...[
              const SizedBox(height: 4),
              Text(subtitle, style: const TextStyle(color: Color(0xFF64748B))),
            ],
          ],
        ),
      );

  Widget _metricCard(String title, String value, IconData icon,
      {Color color = const Color(0xFF2563EB)}) {
    return Card(
      margin: EdgeInsets.zero,
      color: Colors.white,
      elevation: 0,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(16),
        side: const BorderSide(color: Color(0xFFDDE6F0)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Row(
          children: [
            Container(
              width: 44,
              height: 44,
              decoration: BoxDecoration(
                color: color.withValues(alpha: 0.09),
                borderRadius: BorderRadius.circular(13),
              ),
              child: Icon(icon, color: color, size: 23),
            ),
            const SizedBox(width: 12),
            Expanded(child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(title, style: const TextStyle(fontSize: 12,
                    fontWeight: FontWeight.w500, color: Color(0xFF64748B))),
                const SizedBox(height: 5),
                Text(value,
                    style: const TextStyle(fontWeight: FontWeight.w700,
                        fontSize: 15, height: 1.3, color: Color(0xFF0F172A))),
              ],
            )),
          ],
        ),
      ),
    );
  }

  Widget _metrics() {
    final fallEvents = _history.where((event) => event.isFall).toList();
    final lastFall = fallEvents.isEmpty ? null : fallEvents.first;
    return LayoutBuilder(builder: (context, constraints) {
      final columns = constraints.maxWidth > 630 ? 2 : 1;
      final itemWidth = (constraints.maxWidth - (columns - 1) * 12) / columns;
      return Wrap(
        spacing: 12,
        runSpacing: 12,
        children: [
          SizedBox(width: itemWidth, child: _metricCard(
            'Trạng thái kết nối', _connectionLabel, Icons.wifi_tethering,
            color: _autoError == null ? const Color(0xFF2563EB) : Colors.red,
          )),
          SizedBox(width: itemWidth, child: _metricCard(
            'Thiết bị theo dõi', '$_deviceId · $_deviceName', Icons.sensors,
          )),
          SizedBox(width: itemWidth, child: _metricCard(
            'Số lần ghi nhận ngã', '${fallEvents.length} sự kiện',
            Icons.notification_important_outlined, color: Colors.deepOrange,
          )),
          SizedBox(width: itemWidth, child: _metricCard(
            'Cảnh báo ngã gần nhất',
            lastFall == null ? 'Chưa có' : _formatTime(lastFall.timestamp),
            Icons.history_toggle_off,
          )),
        ],
      );
    });
  }

  // Presentation only: no reads, writes, timers or business logic.
  Widget _dashboardDetail(IconData icon, String title, String value) => Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, size: 21, color: const Color(0xFF2563EB)),
          const SizedBox(width: 10),
          Expanded(child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(title, style: const TextStyle(fontSize: 12,
                  color: Color(0xFF64748B))),
              const SizedBox(height: 3),
              Text(value, style: const TextStyle(fontSize: 14,
                  fontWeight: FontWeight.w600, color: Color(0xFF0F172A))),
            ],
          )),
        ],
      );

  Widget _designPanel(String heading, IconData icon, Widget body) => Container(
    padding: const EdgeInsets.all(16),
    decoration: BoxDecoration(gradient: const LinearGradient(
      begin: Alignment.topLeft, end: Alignment.bottomRight,
      colors: [Color(0xFFFCFDFF), Color(0xFFF5F7FB)]),
      borderRadius: BorderRadius.circular(14),
      border: Border.all(color: const Color(0xFFDDE5F1)),
      boxShadow: const [BoxShadow(color: Color(0x24406491), blurRadius: 9, offset: Offset(0, 4))]),
    child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Row(children: [Icon(icon, color: const Color(0xFF1476D0), size: 25),
        const SizedBox(width: 10), Expanded(child: Text(heading, style: const TextStyle(
          fontSize: 18, fontWeight: FontWeight.w700, color: Color(0xFF10214B))))]),
      const SizedBox(height: 14), body,
    ]));

  Widget _statusStrip(IconData icon, String value, Color color) => Container(
    constraints: const BoxConstraints(minHeight: 66), padding: const EdgeInsets.all(12),
    decoration: BoxDecoration(gradient: LinearGradient(colors: [
      Color.alphaBlend(color.withValues(alpha: 0.11), Colors.white),
      Color.alphaBlend(color.withValues(alpha: 0.15), Colors.white)]),
      borderRadius: BorderRadius.circular(10)),
    child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
      Icon(icon, size: 34, color: color), const SizedBox(width: 10),
      Flexible(child: Text(value, style: TextStyle(color: color, fontSize: 20,
        fontWeight: FontWeight.w800), textAlign: TextAlign.center))]));

  Widget _dashboardShortcut(IconData icon, String label, int tab) => Card(
    margin: EdgeInsets.zero,
    color: const Color(0xFFEFF6FF), elevation: 4,
    child: ListTile(contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 7),
      leading: Container(width: 42, height: 42, decoration: BoxDecoration(
        color: const Color(0xFFD7E9FF), borderRadius: BorderRadius.circular(12)),
        child: Icon(icon, color: const Color(0xFF1269BF), size: 25)),
      title: Text(label, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: Color(0xFF10214B))),
      trailing: const Icon(Icons.chevron_right), onTap: () => setState(() => _selectedTab = tab)));

  // Presentation only: use the same 60-second validity window as polling.
  bool get _hasFreshLive {
    final sample = _latest;
    if (!_isRealAi || !_autoEnabled || _autoError != null ||
        _lastAutoReceiveAt == null || sample == null || sample.source != 'live') {
      return false;
    }
    final age = DateTime.now().difference(sample.timestamp);
    return age >= const Duration(seconds: -60) && age <= const Duration(seconds: 60);
  }

  Widget _buildDashboard() {
    final pending = _pendingFalls;
    final pendingFall = pending.isEmpty ? null : pending.first;
    final sample = _latest;
    final age = sample == null ? null : DateTime.now().difference(sample.timestamp);
    final fresh = age != null && age >= const Duration(seconds: -60) && age <= const Duration(seconds: 60);
    final currentSample = fresh ? sample : null;
    final showingRecordedFall = pendingFall != null;
    final latest = pendingFall ?? currentSample;
    final falls = _history.where((event) => event.isFall).toList();
    final lastFall = falls.isEmpty ? null : falls.first;
    final offline = _autoError != null;
    final statusColor = showingRecordedFall ? const Color(0xFFB91C1C) : offline ? const Color(0xFFB45309) : latest == null
        ? const Color(0xFF64748B) : latest.isFall ? const Color(0xFFB91C1C) : const Color(0xFF15803D);
    final status = showingRecordedFall ? 'Cảnh báo chưa xác minh' : offline ? 'Mất kết nối / lỗi dữ liệu' : latest == null ? 'Chưa có dữ liệu mới'
        : latest.isFall ? 'AI đang phát hiện té ngã' : 'Bình thường';
    final running = _autoEnabled && !offline;
    final live = _hasFreshLive;
    final current = _latest;
    final source = live ? 'LIVE' : _isLocalMock ? 'MOCK' :
        _isSimulated ? 'API MOCK' : current?.source == 'replay' ? 'REPLAY' :
        current?.source == 'ai' ? 'AI' : null;
    final badgeColor = live ? const Color(0xFF166534) : const Color(0xFF245B94);
    final activityLabel = offline ? 'Mất kết nối' : live ? 'Đang giám sát' :
        source == 'REPLAY' && running ? 'Đang phát lại' :
        _isSimulated ? 'Dữ liệu mô phỏng' :
        running ? 'Chờ dữ liệu LIVE mới' : 'Chưa chạy giám sát';
    final statusPanel = _designPanel('Trạng thái giám sát', Icons.monitor_outlined,
      _statusStrip(showingRecordedFall ? Icons.warning_amber_rounded : offline ? Icons.wifi_off : latest == null ? Icons.sensors_off_outlined :
        latest.isFall ? Icons.warning_amber_rounded : Icons.directions_walk, status, statusColor));
    final timePanel = _designPanel('Cập nhật gần nhất', Icons.schedule_outlined,
      Container(alignment: Alignment.center, constraints: const BoxConstraints(minHeight: 66),
        child: Text(currentSample == null ? 'Chưa có dữ liệu' : _formatTime(currentSample.timestamp),
          textAlign: TextAlign.center, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w600))));
    final connectionPanel = _designPanel('Trạng thái kết nối', Icons.wifi,
      _statusStrip(offline ? Icons.wifi_off : Icons.wifi_tethering, _connectionLabel,
        offline ? const Color(0xFFB45309) : running && _lastAutoReceiveAt != null
          ? const Color(0xFF15803D) : const Color(0xFF64748B)));
    final historyPanel = _designPanel('Lịch sử té ngã gần nhất', Icons.format_list_bulleted,
      Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Container(padding: const EdgeInsets.all(10), decoration: BoxDecoration(
          color: const Color(0xFFDDE6F2), borderRadius: BorderRadius.circular(6)),
          child: const Row(children: [Expanded(child: Text('Thời gian', style: TextStyle(fontWeight: FontWeight.bold))),
            Expanded(child: Text('Sự kiện', style: TextStyle(fontWeight: FontWeight.bold)))])),
        if (falls.isEmpty) const Padding(padding: EdgeInsets.symmetric(vertical: 38),
          child: Text('Chưa ghi nhận sự kiện té ngã', textAlign: TextAlign.center)),
        for (final event in falls.take(4)) ...[
          InkWell(onTap: () => _openEvent(event), child: Padding(padding: const EdgeInsets.symmetric(vertical: 12),
            child: Row(children: [Expanded(child: Text(_formatTime(event.timestamp))),
              Expanded(child: Text('Té ngã · ${_sourceLabel(event)}', style: const TextStyle(color: Color(0xFFB91C1C))))]))),
          const Divider(height: 1),
        ],
        Align(alignment: Alignment.centerRight, child: TextButton(onPressed: () => setState(() => _selectedTab = 1),
          child: const Text('Xem lịch sử'))),
      ]));
    final alertPanel = _designPanel('Cảnh báo gần đây', Icons.notifications_none_rounded,
      InkWell(onTap: lastFall == null ? null : () => _openEvent(lastFall), child: Container(
        constraints: const BoxConstraints(minHeight: 208), padding: const EdgeInsets.all(18),
        decoration: BoxDecoration(color: lastFall == null ? const Color(0xFFE2F1F2) : const Color(0xFFFCE4E6),
          borderRadius: BorderRadius.circular(12)),
        child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
          Icon(lastFall == null ? Icons.check_circle_outline : Icons.warning_amber_rounded,
            size: 48, color: lastFall == null ? const Color(0xFF15803D) : const Color(0xFFB91C1C)),
          const SizedBox(height: 12), Text(lastFall == null ? 'Chưa có cảnh báo' : 'Phát hiện té ngã',
            style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
          if (lastFall != null) ...[const SizedBox(height: 8), Text(_formatTime(lastFall.timestamp)),
            Text(_sourceLabel(lastFall)), Text(_verificationLabel(lastFall))],
        ]))));
    return _page([
      Wrap(alignment: WrapAlignment.spaceBetween, crossAxisAlignment: WrapCrossAlignment.center,
        spacing: 16, runSpacing: 10, children: [
          Row(mainAxisSize: MainAxisSize.min, children: [const Icon(Icons.sensors, color: Color(0xFF1476D0), size: 30),
            const SizedBox(width: 10), Text(live ? 'Giám sát LIVE' : 'Giám sát',
              style: const TextStyle(fontSize: 30, fontWeight: FontWeight.w800, color: Color(0xFF10214B)))]),
          Wrap(spacing: 12, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
            if (source != null) Container(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 9),
              decoration: BoxDecoration(color: live ? const Color(0xFFC1EFC8) : const Color(0xFFD7E7FA),
                borderRadius: BorderRadius.circular(30)),
              child: Row(mainAxisSize: MainAxisSize.min, children: [
                Icon(Icons.circle, size: 12, color: badgeColor), const SizedBox(width: 8),
                Text(source, style: TextStyle(color: badgeColor, fontSize: 17, fontWeight: FontWeight.w800)),
              ])),
            Text(activityLabel, style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700,
              color: offline ? const Color(0xFFB45309) : badgeColor)),
          ]),
        ]),
      const SizedBox(height: 8),
      Text(_deviceId,
        style: const TextStyle(color: Color(0xFF64748B))),
      const SizedBox(height: 22),
      LayoutBuilder(builder: (context, c) => c.maxWidth >= 720 ? IntrinsicHeight(child: Row(crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [Expanded(child: statusPanel), const SizedBox(width: 14), Expanded(child: timePanel),
          const SizedBox(width: 14), Expanded(child: connectionPanel)])) : Column(children: [statusPanel,
          const SizedBox(height: 12), connectionPanel, const SizedBox(height: 12), timePanel])),
      if (showingRecordedFall || latest?.source == 'replay' || offline) Padding(
        padding: const EdgeInsets.only(top: 12), child: Text(offline ? _autoError! :
          latest?.source == 'replay' ? 'REPLAY — dữ liệu đã thu, không phải sự cố LIVE.' :
          'Cảnh báo chưa xác minh; kết quả AI mới không tự xóa cảnh báo.',
          style: const TextStyle(color: Color(0xFF9A3412), fontWeight: FontWeight.w600))),
      if (pendingFall != null) Card(
        color: const Color(0xFFFCE4E6),
        child: Padding(padding: const EdgeInsets.all(16), child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text('${pending.length} sự kiện chưa xác minh', style: const TextStyle(
              fontWeight: FontWeight.w700, color: Color(0xFFB91C1C))),
            const SizedBox(height: 6),
            Text('Gần nhất: ${_formatTime(pendingFall.timestamp)} · ${_sourceLabel(pendingFall)}'),
            const SizedBox(height: 10),
            FilledButton.icon(
              style: FilledButton.styleFrom(backgroundColor: const Color(0xFFB91C1C)),
              onPressed: () => _openEvent(pendingFall),
              icon: const Icon(Icons.check_circle_outline),
              label: const Text('Đã kiểm tra — xác minh sự kiện')),
            const SizedBox(height: 8),
            OutlinedButton.icon(onPressed: _bulkSaving ? null : () => setState(() {
              _selectedFallKeys.clear();
              _selectedTab = 1;
            }), icon: const Icon(Icons.checklist),
              label: const Text('Chọn nhiều sự kiện')),
            const SizedBox(height: 8),
            OutlinedButton.icon(onPressed: _bulkSaving ? null : () => _verifyBatch(pending),
              icon: const Icon(Icons.done_all),
              label: Text('Xác minh tất cả (${pending.length})')),
          ])),
      ),
      const SizedBox(height: 16),
      LayoutBuilder(builder: (context, c) => c.maxWidth >= 720 ? IntrinsicHeight(child: Row(crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [Expanded(flex: 6, child: historyPanel), const SizedBox(width: 14), Expanded(flex: 5, child: alertPanel)]))
        : Column(children: [
          _dashboardShortcut(Icons.history, 'Lịch sử té ngã', 1),
          const SizedBox(height: 12), alertPanel,
          const SizedBox(height: 8), _dashboardShortcut(Icons.settings_outlined, 'Cài đặt', 4),
        ])),
      const SizedBox(height: 16),
      if (_canPoll) Card(child: ListTile(
        leading: Icon(_autoEnabled ? Icons.sensors : Icons.play_circle_outline, color: const Color(0xFF1476D0)),
        title: Text(_autoEnabled ? 'Đang giám sát tự động' : 'Bắt đầu giám sát'),
        subtitle: const Text('Cập nhật theo chu kỳ hiện tại'),
        trailing: FilledButton(onPressed: (_busy || _loadingHistory) ? null : () {
          if (_autoEnabled) { _stopAutomatic(); } else { _startAutomatic(); }
        }, child: Text(_autoEnabled ? 'Dừng' : 'Bắt đầu')))),
      Card(child: ExpansionTile(title: const Text('Thông tin kỹ thuật và công cụ thử nghiệm'),
        leading: const Icon(Icons.tune), childrenPadding: const EdgeInsets.all(12), children: [
          if (latest != null && latest.confidence != null) Text('Confidence: ${(latest.confidence! * 100).toStringAsFixed(1)}%'),
      if (_isSimulated) Card(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text('Điều khiển demo', style: Theme.of(context).textTheme.titleMedium),
              const SizedBox(height: 12),
              FilledButton.icon(
                onPressed: (_busy || _loadingHistory || _autoEnabled) ? null :
                    () => _runPrediction(),
                icon: const Icon(Icons.casino_outlined),
                label: const Text('Random 0 hoặc 1'),
              ),
              if (_isSimulated) ...[
                const SizedBox(height: 8),
                OutlinedButton.icon(
                  onPressed: (_busy || _loadingHistory || _autoEnabled) ? null :
                      () => _runPrediction(forcedValue: 0),
                  icon: const Icon(Icons.check_circle_outline),
                  label: const Text('Mô phỏng 0 — Không ngã'),
                ),
                const SizedBox(height: 8),
                OutlinedButton.icon(
                  onPressed: (_busy || _loadingHistory || _autoEnabled) ? null :
                      () => _runPrediction(forcedValue: 1),
                  icon: const Icon(Icons.warning_amber_outlined),
                  label: const Text('Mô phỏng 1 — Ngã'),
                ),
              ],
            ],
          ),
        ),
      ),
      const SizedBox(height: 12),
      Container(
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(
          color: const Color(0xFFFFF7ED),
          border: Border.all(color: const Color(0xFFFED7AA)),
          borderRadius: BorderRadius.circular(12),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Icon(Icons.info_outline, size: 19, color: Color(0xFF9A3412)),
            const SizedBox(width: 9),
            Expanded(child: Text(_isRealAi ? 'AI thử nghiệm · REPLAY hoặc LIVE theo phiên thu. Chỉ giám sát khi app mở; chưa dùng để giám sát an toàn thực tế.' : 'DEMO ONLY · dữ liệu MOCK/API MOCK không phải AI thật. Cảnh báo Telegram chỉ chạy khi đã nhập mã hợp lệ và Netlify Function hoạt động. Không dùng để giám sát an toàn thực tế.',
                style: const TextStyle(fontSize: 12, height: 1.4,
                    color: Color(0xFF9A3412), fontWeight: FontWeight.w600))),
          ],
        ),
      ),
        ])),
    ], maxWidth: 1600);
  }

  Widget _emptyPanel(IconData icon, String heading, String description) => Card(
    child: Padding(padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 44),
      child: Column(children: [
        Container(width: 74, height: 74, decoration: const BoxDecoration(
          color: Color(0xFFEAF2FD), shape: BoxShape.circle),
          child: Icon(icon, size: 36, color: const Color(0xFF2164C5))),
        const SizedBox(height: 16),
        Text(heading, textAlign: TextAlign.center, style: const TextStyle(
          fontSize: 19, fontWeight: FontWeight.w700, color: Color(0xFF17243B))),
        const SizedBox(height: 8),
        Text(description, textAlign: TextAlign.center,
          style: const TextStyle(color: Color(0xFF64748B), height: 1.5)),
      ])),
  );

  Widget _buildAlerts() {
    final falls = _history.where((p) => p.isFall).toList();
    final pending = _unverifiedFalls;
    final selected = pending.where((p) => _selectedFallKeys.contains(_fallKey(p))).toList();
    final allSelected = pending.isNotEmpty && selected.length == pending.length;
    return _page([
      _sectionTitle('Lịch sử té ngã',
          subtitle: '${falls.length} sự kiện ngã đã lưu · ${pending.length} chưa xác minh'),
      if (_loadingHistory)
        const Center(child: CircularProgressIndicator())
      else if (falls.isEmpty)
        _emptyPanel(Icons.history_rounded, 'Chưa có sự kiện té ngã', 'Các sự kiện được ghi nhận sẽ xuất hiện tại đây.')
      else ...[
        Card(child: Padding(padding: const EdgeInsets.all(12), child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            CheckboxListTile(contentPadding: EdgeInsets.zero, controlAffinity: ListTileControlAffinity.leading,
              title: const Text('Chọn tất cả sự kiện chưa xác minh'),
              subtitle: Text('Đã chọn ${selected.length}/${pending.length} · mọi nguồn dữ liệu'),
              value: allSelected, onChanged: _bulkSaving || pending.isEmpty ? null : (v) => setState(() {
                _selectedFallKeys.clear();
                if (v == true) _selectedFallKeys.addAll(pending.map(_fallKey));
              })),
            FilledButton.icon(onPressed: _bulkSaving || selected.isEmpty ? null : () => _verifyBatch(selected),
              icon: const Icon(Icons.done_all), label: Text('Xác minh ${selected.length} sự kiện đã chọn')),
            TextButton(onPressed: _bulkSaving || selected.isEmpty ? null : () => setState(_selectedFallKeys.clear),
              child: const Text('Bỏ chọn tất cả')),
          ]))),
        ...falls.map((p) => _eventCard(p, selectable: true)),
      ],
    ]);
  }

  Widget _buildHistory() {
    final falls = _history.where((p) => p.isFall).toList();
    return _page([
      _sectionTitle('Lịch sử sự kiện', subtitle: '${falls.length} sự kiện té ngã đã ghi nhận trên thiết bị'),
      if (_loadingHistory) const Center(child: CircularProgressIndicator())
      else if (falls.isEmpty) _emptyPanel(Icons.history_rounded, 'Chưa có sự kiện', 'Các sự kiện té ngã sẽ xuất hiện tại đây.')
      else ...falls.map(_eventCard),
    ]);
  }

  Widget _eventCard(Prediction prediction, {bool selectable = false}) => Card(
        margin: const EdgeInsets.only(bottom: 10),
        color: const Color(0xFFF5F9FF),
        child: ListTile(
          isThreeLine: true,
          contentPadding: const EdgeInsets.symmetric(vertical: 6, horizontal: 14),
          onTap: () => _openEvent(prediction),
          leading: selectable && prediction.verificationStatus == 'unverified'
            ? Checkbox(value: _selectedFallKeys.contains(_fallKey(prediction)),
                onChanged: _bulkSaving ? null : (v) => setState(() {
                  if (v == true) { _selectedFallKeys.add(_fallKey(prediction)); }
                  else { _selectedFallKeys.remove(_fallKey(prediction)); }
                })) : Container(width: 46, height: 46,
            decoration: BoxDecoration(borderRadius: BorderRadius.circular(12),
              color: prediction.isFall ? const Color(0xFFFFE8E8) : const Color(0xFFE7F6EC)),
            child: Icon(prediction.isFall ? Icons.warning_amber_rounded : Icons.check_circle_outline,
              color: prediction.isFall ? const Color(0xFFB91C1C) : const Color(0xFF15803D))),
          title: Text(prediction.isFall ? 'Phát hiện té ngã' : 'Bình thường',
              style: const TextStyle(fontWeight: FontWeight.bold)),
          subtitle: Text('${_formatTime(prediction.timestamp)}\n'
              '${prediction.deviceId} · ${_sourceLabel(prediction)} · '
              '${_verificationLabel(prediction)}'),
          trailing: prediction.isFall ? PopupMenuButton<String>(
            tooltip: 'Xác minh sự kiện',
            icon: const Icon(Icons.more_vert),
            enabled: !_bulkSaving,
            onSelected: (status) => _markVerification(prediction, status),
            itemBuilder: (context) => const [
              PopupMenuItem(value: 'confirmed', child: Text('Cảnh báo đúng')),
              PopupMenuItem(value: 'false_alarm', child: Text('Cảnh báo sai')),
              PopupMenuItem(value: 'unverified', child: Text('Chưa xác minh')),
            ],
          ) : const Icon(Icons.chevron_right),
        ),
      );

  Widget _buildCamera() => _page([
        _sectionTitle('Camera phòng giám sát',
            subtitle: 'Một phòng · Một người · Video minh họa, chưa kết nối camera thật'),
        const DemoVideoPlayer(),
        const SizedBox(height: 12),
        const Card(
          child: ListTile(
            leading: Icon(Icons.info_outline),
            title: Text('Đây là video dựng mô phỏng'),
            subtitle: Text('Không có camera thật, không có livestream và không '
                'có AI phân tích hình ảnh. Mỗi sự kiện trong lịch sử chỉ liên '
                'kết tới video minh họa chung, không phải bản ghi thực tế.'),
          ),
        ),
        const SizedBox(height: 12),
        FilledButton.tonalIcon(
          onPressed: () => setState(() => _selectedTab = 1),
          icon: const Icon(Icons.history),
          label: const Text('Đến Cảnh báo để xem sự kiện'),
        ),
      ], maxWidth: 760);

  Widget _channelHeading(IconData icon, String title, String subtitle, Color color) => Row(children: [
    Container(width: 52, height: 52, decoration: BoxDecoration(color: color,
      borderRadius: BorderRadius.circular(14)), child: Icon(icon, color: Colors.white, size: 27)),
    const SizedBox(width: 14), Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start,
      children: [Text(title, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800,
        color: Color(0xFF10214B))), const SizedBox(height: 4), Text(subtitle,
        style: const TextStyle(color: Color(0xFF64748B), fontSize: 13))]))]);

  Widget _externalChannel(IconData icon, String title, String subtitle, Color color) => Card(
    child: Padding(padding: const EdgeInsets.all(18), child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        _channelHeading(icon, title, subtitle, color), const SizedBox(height: 14),
        const Text('Cảnh báo LIVE được gửi từ chương trình Python trên máy tính.'),
        const SizedBox(height: 10), Container(padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(color: const Color(0xFFDDEBFC), borderRadius: BorderRadius.circular(12)),
          child: const Row(children: [Icon(Icons.info_outline, color: Color(0xFF1269BF)), SizedBox(width: 10),
            Expanded(child: Text('Quản lý tại backend · Chưa có trạng thái gửi trực tiếp trong app'))]))])));

  Widget _buildAccount() => _page([
        _sectionTitle('Cài đặt',
            subtitle: 'Quản lý thiết bị và thông báo'),
        _sectionTitle('Kênh thông báo'),
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                _channelHeading(Icons.phone_android_rounded, 'Thông báo điện thoại', 'Firebase Cloud Messaging · Android', const Color(0xFF0868C8)),
                const SizedBox(height: 8),
                Text(_pushStatus),
                if (_lastPushSummary != null) ...[
                  const SizedBox(height: 8),
                  Text('Push gần nhất: $_lastPushSummary',
                      style: const TextStyle(color: Colors.deepOrange)),
                ],
                const SizedBox(height: 8),
                Text(_pushToken == null
                    ? 'Chưa có mã thiết bị. Mở ứng dụng trên Samsung M55 có Internet và cấp quyền thông báo.'
                    : 'Mã FCM đã sẵn sàng. Chỉ sao chép vào file cấu hình riêng trên máy tính; không gửi mã này lên GitHub hoặc chat.'),
                const SizedBox(height: 8),
                OutlinedButton.icon(
                  onPressed: _pushToken == null ? null : () async {
                    await Clipboard.setData(ClipboardData(text: _pushToken!));
                    if (mounted) _showMessage('Đã sao chép mã thiết bị FCM.');
                  },
                  icon: const Icon(Icons.copy),
                  label: const Text('Sao chép mã FCM của điện thoại'),
                ),
                const Text('FCM nhận push mà không cần mở Chrome. Không bảo đảm giao tin tức thì hoặc khi thiết bị mất mạng. Lịch sử push chỉ được lưu khi mở app.',
                    style: TextStyle(fontSize: 12, color: Colors.deepOrange)),
              ],
            ),
          ),
        ),
        _externalChannel(Icons.send_rounded, 'Telegram', 'Telegram Bot', const Color(0xFF229ED9)),
        _externalChannel(Icons.chat_bubble_outline_rounded, 'Zalo', 'Zalo Official Account', const Color(0xFF0068FF)),
        if (_isSimulated) Card(child: ExpansionTile(
          leading: const Icon(Icons.tune), title: const Text('Cài đặt nâng cao — DEMO'),
          childrenPadding: const EdgeInsets.all(12), children: [
        if (_isSimulated) Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const Text('ĐĂNG NHẬP DEMO — KHÔNG PHẢI XÁC THỰC THẬT',
                    style: TextStyle(fontWeight: FontWeight.bold,
                        color: Colors.deepOrange, fontSize: 12)),
                const SizedBox(height: 10),
                if (_demoCurrentUser == null) ...[
                  TextField(
                    controller: _demoUsername,
                    decoration: const InputDecoration(
                      labelText: 'Tên người dùng demo',
                      border: OutlineInputBorder(),
                      prefixIcon: Icon(Icons.person_outline),
                    ),
                  ),
                  const SizedBox(height: 10),
                  TextField(
                    controller: _demoCode,
                    obscureText: true,
                    decoration: const InputDecoration(
                      labelText: 'Mã demo bất kỳ (không nhập mật khẩu thật)',
                      border: OutlineInputBorder(),
                      prefixIcon: Icon(Icons.lock_outline),
                    ),
                  ),
                  const SizedBox(height: 10),
                  FilledButton.icon(
                    onPressed: () {
                      final name = _demoUsername.text.trim();
                      if (name.isEmpty || _demoCode.text.length < 4) {
                        _showMessage('Nhập tên demo và mã demo tối thiểu 4 ký tự.');
                        return;
                      }
                      setState(() {
                        _demoCurrentUser = name;
                        _demoCode.clear();
                      });
                      _showMessage('Đã mở phiên demo. KHÔNG có xác thực thật.');
                    },
                    icon: const Icon(Icons.login),
                    label: const Text('Vào phiên demo'),
                  ),
                ] else ...[
                  ListTile(
                    leading: const Icon(Icons.account_circle_outlined),
                    title: Text('Phiên demo: $_demoCurrentUser'),
                    subtitle: const Text('Chỉ lưu trong bộ nhớ màn hình; '
                        'không có tài khoản server hoặc phân quyền.'),
                  ),
                  OutlinedButton.icon(
                    onPressed: () => setState(() => _demoCurrentUser = null),
                    icon: const Icon(Icons.logout),
                    label: const Text('Thoát phiên demo'),
                  ),
                ],
              ],
            ),
          ),
        ),
        if (_isLocalMock)
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  const Text('Cảnh báo Telegram — DEMO',
                    style: TextStyle(fontWeight: FontWeight.bold)),
                  const SizedBox(height: 8),
                  const Text('Nhập mã kích hoạt đã lưu trên Netlify. '
                    'Không nhập Bot Token. Mã chỉ giữ trong phiên app hiện tại.'),
                  const SizedBox(height: 8),
                  TextField(
                    controller: _telegramPinInput,
                    obscureText: !_showTelegramPin,
                    enableSuggestions: false,
                    autocorrect: false,
                    decoration: InputDecoration(
                      labelText: 'Mã kích hoạt demo (không phải Bot Token)',
                      prefixIcon: const Icon(Icons.password_outlined),
                      border: const OutlineInputBorder(),
                      suffixIcon: IconButton(
                        tooltip: _showTelegramPin ? 'Ẩn mã kích hoạt' : 'Hiện mã kích hoạt',
                        icon: Icon(_showTelegramPin
                            ? Icons.visibility_off_outlined
                            : Icons.visibility_outlined),
                        onPressed: () => setState(
                          () => _showTelegramPin = !_showTelegramPin,
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(height: 8),
                  Row(children: [
                    Expanded(child: FilledButton(
                      onPressed: () {
                        final pin = _telegramPinInput.text.trim();
                        if (pin.length < 12) {
                          _showMessage('Nhập mã demo tối thiểu 12 ký tự.');
                          return;
                        }
                        setState(() {
                          _telegramDemoPin = pin;
                          _telegramStatus = 'Đã bật. Nhấn Mô phỏng 1 hoặc AUTO MOCK để thử.';
                          _lastTelegramAttemptAt = null;
                        });
                        _telegramPinInput.clear();
                      },
                      child: const Text('Bật Telegram'),
                    )),
                    const SizedBox(width: 8),
                    OutlinedButton(
                      onPressed: () => setState(() {
                        _telegramDemoPin = null;
                        _telegramPinInput.clear();
                        _telegramStatus = 'Đã tắt gửi Telegram.';
                      }),
                      child: const Text('Tắt'),
                    ),
                  ]),
                  const SizedBox(height: 8),
                  Text(_telegramStatus),
                  const Text('Chỉ gửi khi MOCK chuyển sang NGÃ. '
                    'Có giới hạn chống lặp; không dùng làm cảnh báo an toàn thật.',
                    style: TextStyle(fontSize: 12, color: Colors.deepOrange)),
                ],
              ),
            ),
          ),
          ])),
        _sectionTitle('Hệ thống'),
        Card(
          child: ListTile(
            leading: const Icon(Icons.sensors),
            title: const Text(_deviceName),
            subtitle: const Text('ID: $_deviceId'),
          ),
        ),
        const Card(
          child: ListTile(
            leading: Icon(Icons.info_outline),
            title: Text('Thông tin dữ liệu'),
            subtitle: Text('Lịch sử lưu cục bộ theo từng trình duyệt hoặc điện thoại, '
                'chưa đồng bộ tài khoản và không dùng cho cảnh báo khẩn cấp.'),
          ),
        ),
      ], maxWidth: 760);
}

// Decorative artwork only; no external assets or dependencies.
class _WifiFallLogo extends StatelessWidget {
  final double size;
  const _WifiFallLogo({required this.size});
  @override
  Widget build(BuildContext context) => SizedBox(width: size, height: size,
    child: const CustomPaint(painter: _WifiFallLogoPainter()));
}
class _WifiFallLogoPainter extends CustomPainter {
  const _WifiFallLogoPainter();
  @override
  void paint(Canvas canvas, Size size) {
    canvas.save(); canvas.scale(size.width / 64, size.height / 64);
    final p = Paint()..color = Colors.white..style = PaintingStyle.stroke
      ..strokeWidth = 4.5..strokeCap = StrokeCap.round..strokeJoin = StrokeJoin.round;
    for (final v in [0.0, 9.0, 18.0]) {
      final arc = Path()..moveTo(5+v*.65, 15+v*.65)
        ..quadraticBezierTo(32, -7+v*1.1, 59-v*.65, 15+v*.65);
      canvas.drawPath(arc, p);
    }
    canvas.drawCircle(const Offset(25, 36), 5, Paint()..color = Colors.white);
    canvas.drawPath(Path()..moveTo(35, 33)..lineTo(30, 45)..lineTo(42, 49)..lineTo(52, 59), p);
    canvas.drawPath(Path()..moveTo(30, 45)..lineTo(19, 52)..lineTo(8, 51), p);
    canvas.drawPath(Path()..moveTo(32, 39)..lineTo(45, 32)..lineTo(53, 37), p);
    canvas.restore();
  }
  @override
  bool shouldRepaint(covariant CustomPainter oldDelegate) => false;
}
class _SidebarWaves extends CustomPainter {
  const _SidebarWaves();
  @override
  void paint(Canvas canvas, Size size) {
    final w = size.width, h = size.height;
    canvas.drawPath(Path()..moveTo(0,h*.2)..cubicTo(w*.35,h*.12,w*.55,h*.94,w,h*.55)
      ..lineTo(w,h)..lineTo(0,h)..close(), Paint()..color = const Color(0xFF1765A3).withValues(alpha:.65));
    canvas.drawPath(Path()..moveTo(0,h*.85)..cubicTo(w*.35,h*.85,w*.68,h*.05,w,h*.25)
      ..lineTo(w,h)..lineTo(0,h)..close(), Paint()..color = const Color(0xFF217CC4).withValues(alpha:.35));
  }
  @override
  bool shouldRepaint(covariant CustomPainter oldDelegate) => false;
}
