#!/usr/bin/env python3
"""Demo: forward NEW AI v16 fall predictions in state/latest.json to ONE Android FCM target.

This is a local research demonstration, NOT a validated emergency monitoring system.
It never changes state/latest.json, never starts a server and never handles Firestore/web push.
Requires GOOGLE_APPLICATION_CREDENTIALS for a Firebase service account stored outside the repo.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
import uuid
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class FallAlert:
    source: str
    device_id: str
    capture_file: str
    timestamp: str
    probability: float
    model: str
    event_id: str


def parse_new_fall(data: object, *, allow_replay_demo: bool,
                   now: datetime | None = None) -> FallAlert | None:
    if not isinstance(data, dict):
        return None
    if data.get('prediction') != 1 or data.get('label') not in ('fall', None):
        return None
    if data.get('model_version') not in ('v16', 'v20'):
        return None
    source = data.get('source')
    if source != 'live' and not (source == 'replay' and allow_replay_demo):
        return None
    stamp = data.get('timestamp')
    if not isinstance(stamp, str):
        return None
    try:
        stamp_dt = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
        if stamp_dt.tzinfo is None:
            return None
        now = now or datetime.now(timezone.utc)
        age_seconds = (now - stamp_dt).total_seconds()
        # Don't resend historical predictions; system clocks must be in sync.
        if not -60 <= age_seconds <= 120:
            return None
        score = float(data.get('fall_probability'))
        if not (0 <= score <= 1):
            return None
    except (ValueError, TypeError, OverflowError):
        return None
    return FallAlert(
        source=source,
        device_id=str(data.get('device_id') or 'ROOM-01')[:80],
        capture_file=Path(str(data.get('capture_file') or 'unknown.csv')).name[:100],
        timestamp=stamp,
        probability=score,
        model=str(data.get('model_version')),
        event_id=str(data.get('event_id') or '')[:100],
    )


def send_alert(fall: FallAlert, token: str) -> str:
    from firebase_admin import messaging  # Imported only for a real send.
    is_demo = fall.source == 'replay'
    try:
        event_time = datetime.fromisoformat(fall.timestamp.replace('Z', '+00:00'))
        local_time = event_time.astimezone(ZoneInfo('Asia/Ho_Chi_Minh')).strftime('%H:%M:%S %d/%m/%Y')
    except (ValueError, TypeError):
        local_time = fall.timestamp
    score = f'{fall.probability * 100:.1f}'.replace('.', ',')
    if is_demo:
        title = 'WiFi Fall Monitor | Dữ liệu phát lại'
        body = (f'{fall.device_id} · Điểm dự đoán AI: {score}% · {local_time}. '
                'Đây là dữ liệu phát lại, không phải cảnh báo trực tiếp.')
    else:
        title = 'WiFi Fall Monitor | Cảnh báo té ngã'
        body = (f'Phát hiện dấu hiệu té ngã · {fall.device_id} · CSI trực tiếp · '
                f'Điểm dự đoán AI: {score}% · {local_time}. '
                'Vui lòng kiểm tra người được giám sát.')
    delivery_id = uuid.uuid4().hex
    message = messaging.Message(
        notification=messaging.Notification(
            title=title,
            body=body,
        ),
        data={
            'type': 'fall_alert',
            'source': fall.source,
            'prediction': '1',
            'model_version': fall.model,
            'device_id': fall.device_id,
            'capture_file': fall.capture_file,
            'timestamp': fall.timestamp,
            'fall_probability': str(fall.probability),
            'event_id': fall.event_id,
            'delivery_id': delivery_id,
        },
        android=messaging.AndroidConfig(priority='high'),
        token=token,
    )
    return messaging.send(message)


def fingerprint(path: Path):
    try:
        s = path.stat()
        return (s.st_mtime_ns, s.st_size)
    except FileNotFoundError:
        return None


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--state-file', type=Path, default=Path('state/latest.json'))
    p.add_argument('--token-file', type=Path, default=Path('state/fcm_device_token.txt'))
    p.add_argument('--allow-replay-demo', action='store_true',
                   help='EXPLICITLY enable alerts for recorded CSI playback')
    p.add_argument('--interval', type=float, default=0.8)
    args = p.parse_args()
    if not 0.3 <= args.interval <= 30:
        p.error('--interval must be 0.3..30 seconds')
    if not args.token_file.is_file() or not args.token_file.read_text(encoding='utf-8').strip():
        p.error(f'FCM token is missing: {args.token_file}. Copy token from Android > Tài khoản.')
    if not os.environ.get('GOOGLE_APPLICATION_CREDENTIALS'):
        p.error('Set GOOGLE_APPLICATION_CREDENTIALS to the private service-account JSON path (OUTSIDE your project).')
    key = Path(os.environ['GOOGLE_APPLICATION_CREDENTIALS'])
    if not key.is_file():
        p.error(f'Service account file not found: {key}')

    import firebase_admin
    firebase_admin.initialize_app(options={'projectId': 'wifi-fall-monitor'})
    print('FCM sender ready. Existing latest.json is intentionally ignored on startup.',flush=True)
    print('Source filter: LIVE + ' + ('REPLAY DEMO' if args.allow_replay_demo else 'no REPLAY'),flush=True)
    print('No browser is necessary. Ctrl+C to stop.',flush=True)
    seen = fingerprint(args.state_file)
    failed_at = 0.0
    while True:
        try:
            fp = fingerprint(args.state_file)
            if fp is None or fp == seen:
                time.sleep(args.interval)
                continue
            if time.monotonic() < failed_at:
                time.sleep(args.interval)
                continue
            # Avoid processing a partially written JSON document.
            raw = args.state_file.read_bytes()
            if fingerprint(args.state_file) != fp:
                time.sleep(args.interval)
                continue
            try:
                item = json.loads(raw.decode('utf-8'))
            except (UnicodeDecodeError, json.JSONDecodeError):
                time.sleep(args.interval)
                continue
            alert = parse_new_fall(item,allow_replay_demo=args.allow_replay_demo)
            if alert is None:
                seen=fp
                time.sleep(args.interval)
                continue
            # Re-read token when the Android app's FCM token has been rotated.
            token = args.token_file.read_text(encoding='utf-8').strip()
            try:
                response = send_alert(alert, token)
                print(f'[FCM] Sent {alert.source.upper()} {alert.model} fall for {alert.capture_file}; id={response}',flush=True)
                seen=fp
                failed_at=0.0
            except Exception as error:
                print(f'[FCM] Delivery error: {type(error).__name__}: {error}',file=sys.stderr,flush=True)
                # Retry only the same event later, do not flood the service.
                failed_at=time.monotonic()+15
            time.sleep(args.interval)
        except KeyboardInterrupt:
            print('Stopped FCM sender.',flush=True)
            return 0
        except OSError as error:
            print(f'[FCM] File access: {error}',file=sys.stderr,flush=True)
            time.sleep(2)


if __name__=='__main__':
    sys.exit(main())
