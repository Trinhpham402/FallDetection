import 'package:firebase_messaging/firebase_messaging.dart';

/// Only requests Android notification permission and obtains a device FCM token.
/// A trusted Python process sends notifications; Flutter NEVER stores server keys.
class FcmAlertService {
  final FirebaseMessaging _messaging = FirebaseMessaging.instance;

  Future<NotificationSettings> requestNotificationPermission() async {
    return _messaging.requestPermission(
      alert: true,
      badge: true,
      sound: true,
      provisional: false,
    );
  }

  Future<String?> getRegistrationToken() => _messaging.getToken();
}
