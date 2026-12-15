"""WiFi Fall Monitor: local v16 REPLAY -> read-only API + optional Telegram DEMO.

Keep the original serve.py untouched. This file must be placed beside serve.py.
It watches state/latest.json; browsing/polling the API NEVER sends Telegram.

SAFETY: Only source='replay', model_version='v16', prediction=1 can send,
with conspicuous demo labeling. No LIVE alert path. No token persisted.
"""
import argparse
from datetime import datetime, timezone
from getpass import getpass
from hashlib import sha256
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time
from zoneinfo import ZoneInfo
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from serve import handler  # reuse the original, already-working read-only API


def telegram_call(token, method, payload=None):
    request = Request(
        f'https://api.telegram.org/bot{token}/{method}',
        data=json.dumps(payload or {}, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json'}, method='POST'
    )
    try:
        with urlopen(request, timeout=8) as response:
            return json.load(response)
    except HTTPError as exc:
        # NEVER print exc/url: the Telegram Bot Token is inside it.
        print(f'[TELEGRAM] HTTP {exc.code}; kiem tra token/chat.', flush=True)
    except (URLError, TimeoutError, OSError, ValueError):
        print('[TELEGRAM] Loi ket noi; kiem tra Internet.', flush=True)
    return None


def configure_chat():
    print('1. Mo bot cua ban tren Telegram, bam Start va gui /start (hoac hi).')
    print('2. Bot Token chi nhap trong terminal, KHONG luu vao file.')
    token = getpass('Telegram Bot Token (an): ').strip()
    if not token or ':' not in token:
        print('Token khong hop le.')
        return None
    me = telegram_call(token, 'getMe')
    if not me or not me.get('ok'):
        print('Chua xac minh duoc bot.')
        return None
    print('Bot da xac nhan: @' + str(me.get('result', {}).get('username', '?')))
    for _ in range(3):
        res = telegram_call(token, 'getUpdates', {'limit': 100, 'timeout': 0})
        if res is None or not res.get('ok'):
            print('Khong doc duoc tin nhan; kiem tra webhook/getUpdates.')
            return None
        chats = {}
        for event in res.get('result', []):
            msg = event.get('message') or event.get('edited_message') or {}
            chat = msg.get('chat') or {}
            if chat.get('id') is not None:
                chats[str(chat['id'])] = chat
        if chats:
            options = list(chats.items())
            for index, (_, c) in enumerate(options, 1):
                name = c.get('title') or c.get('first_name') or c.get('username') or 'Chat'
                print(f'  {index}. {name} ({c.get("type", "unknown")})')
            while True:
                answer = input('Chon so thu tu chat nhan DEMO: ').strip()
                if answer.isdigit() and 1 <= int(answer) <= len(options):
                    return token, options[int(answer) - 1][0]
                print('Nhap so thu tu hop le.')
        input('Chua co chat. Hay gui /start cho bot va nhan Enter...')
    print('Khong tim thay chat. Dung chuong trinh.')
    return None


def valid_fresh_replay_fall(item, *, now=None):
    """Reject non-fall, non-v16, LIVE, stale, future, malformed states."""
    if not isinstance(item, dict):
        return False
    if item.get('source') not in ('replay', 'live') or item.get('model_version') not in ('v16', 'v20'):
        return False
    if type(item.get('prediction')) is not int or item['prediction'] != 1:
        return False
    if not isinstance(item.get('device_id'), str):
        return False
    try:
        ts = datetime.fromisoformat(item['timestamp'].replace('Z', '+00:00'))
        if ts.tzinfo is None:
            return False
        age = ((now or datetime.now(timezone.utc)) - ts).total_seconds()
        return -5 <= age <= 60
    except (ValueError, TypeError, KeyError, AttributeError):
        return False


def replay_key(item):
    """One demo alert per recorded capture, even if replayed with a new event_id."""
    # Only use exact saved capture metadata, never user-written Telegram text.
    return '|'.join(str(item.get(k, '')) for k in
                    ('model_version', 'device_id', 'node_id', 'capture_file'))


def demo_message(item):
    try:
        percent = f'{float(item["fall_probability"]) * 100:.2f}%'
    except (TypeError, ValueError, KeyError):
        percent = 'khong co'
    return (f"🧪 [DEMO/REPLAY] AI {item['model_version']} PHÁT HIỆN NGÃ (THỬ NGHIỆM)\n"
            f"Thiết bị: {item.get('device_id', 'unknown')}\n"
            f"File CSI đã thu: {item.get('capture_file', 'unknown')}\n"
            f"Điểm phát hiện: {percent}\n"
            f"Thời điểm xử lý: {item.get('timestamp', 'unknown')}\n"
            "⚠️ Dữ liệu đã thu và phát lại, KHÔNG PHẢI sự cố LIVE. "
            "Không dùng để giám sát an toàn thực tế.")


def local_event_time(item):
    try:
        stamp = datetime.fromisoformat(str(item['timestamp']).replace('Z', '+00:00'))
        return stamp.astimezone(ZoneInfo('Asia/Ho_Chi_Minh')).strftime('%H:%M:%S %d/%m/%Y (GMT+7)')
    except (ValueError, TypeError, KeyError, AttributeError):
        return str(item.get('timestamp', 'Không rõ'))



def live_message(item):
    try:
        percent = f'{float(item["fall_probability"]) * 100:.1f}'.replace('.', ',') + '%'
    except (TypeError, ValueError, KeyError):
        percent = 'không có'
    return ("⚠️ WIFI FALL MONITOR\n"
            "CẢNH BÁO: PHÁT HIỆN DẤU HIỆU TÉ NGÃ\n"
            f"Thiết bị: {item.get('device_id', '?')}\n"
            "Nguồn dữ liệu: CSI trực tiếp từ ESP32\n"
            f"Điểm dự đoán AI: {percent}\n"
            f"Thời điểm: {local_event_time(item)}\n"
            f"Bản ghi CSI: {Path(str(item.get('capture_file', '?'))).name}\n"
            "Vui lòng kiểm tra người được giám sát.")

class ReplayNotifier:
    def __init__(self, token, chat_id, history_path, cooldown_seconds=60,
                 call=telegram_call, clock=time.monotonic):
        self.token = token
        self.chat_id = chat_id
        self.history_path = Path(history_path)
        self.cooldown = max(0, cooldown_seconds)
        self.call = call
        self.clock = clock
        self.last_sent_at = float('-inf')
        self.sent = self._read_history()

    def _read_history(self):
        try:
            raw = json.loads(self.history_path.read_text(encoding='utf-8'))
            if not isinstance(raw, dict) or not isinstance(raw.get('sent'), list):
                raise ValueError('invalid format')
            return set(str(x) for x in raw['sent'])
        except FileNotFoundError:
            return set()
        except (OSError, ValueError, TypeError):
            # Fail closed; do not resend when a history file is corrupted.
            raise RuntimeError('Loi file chong gui trung Telegram; khong gui canh bao.')

    def _save_history(self):
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.history_path.with_suffix(self.history_path.suffix + '.tmp')
        tmp.write_text(json.dumps({'sent': sorted(self.sent)}, ensure_ascii=False), encoding='utf-8')
        tmp.replace(self.history_path)

    def inspect(self, item, *, now=None):
        if not valid_fresh_replay_fall(item, now=now):
            return 'SKIP: không có cảnh báo ngã LIVE mới hợp lệ'
        key = replay_key(item)
        if not key or not item.get('capture_file') or key in self.sent:
            return 'SKIP: da gui cho phien CSI nay'
        if self.clock() - self.last_sent_at < self.cooldown:
            return 'SKIP: cooldown; khong gui them DEMO'
        response = self.call(self.token, 'sendMessage',
                             {'chat_id': self.chat_id, 'text': live_message(item) if item.get('source') == 'live' else demo_message(item)})
        if not response or not response.get('ok'):
            return 'ERROR: Telegram chua xac nhan; xem log'
        self.sent.add(key)
        self.last_sent_at = self.clock()
        self._save_history()
        if item.get('source') == 'live':
            return 'SENT: cảnh báo CSI LIVE qua Telegram'
        return 'SENT: cảnh báo dữ liệu phát lại qua Telegram'


def watch_latest(state_path, notifier, stop, interval=1):
    path = Path(state_path)
    # Baseline is intentionally ignored on startup: never send an old alarm.
    try:
        last = sha256(path.read_bytes()).hexdigest()
    except OSError:
        last = None
    print(f'Watching {path} for new v16/v20 LIVE fall alerts (existing state ignored).', flush=True)
    while not stop.wait(interval):
        try:
            content = path.read_bytes()
            fingerprint = sha256(content).hexdigest()
            if fingerprint == last:
                continue
            payload = json.loads(content)
            # Do not consume changed-but-incomplete JSON until it is valid.
            last = fingerprint
            print('[TELEGRAM] ' + notifier.inspect(payload), flush=True)
        except (FileNotFoundError, ValueError, UnicodeDecodeError):
            continue
        except OSError:
            continue
        except Exception as exc:
            # No exception details (may include private connection URLs).
            print(f'[TELEGRAM] Watcher error: {type(exc).__name__}', flush=True)


def main():
    p = argparse.ArgumentParser(description='WiFi Fall Monitor read-only API + Telegram alerts')
    p.add_argument('--port', type=int, default=8000)
    p.add_argument('--state', default='state/latest.json')
    p.add_argument('--sent-history', default='state/telegram_v16_demo_sent.json')
    p.add_argument('--cooldown', type=int, default=60)
    p.add_argument('--allow-replay-demo', action='store_true',
                   help='Enable sender; replay notifications remain labeled as replay')
    args = p.parse_args()
    if not args.allow_replay_demo:
        p.error('Thêm --allow-replay-demo để bật sender (cảnh báo LIVE vẫn được hỗ trợ).')
    print('Telegram sender: LIVE CSI alerts enabled; replay alerts remain clearly labeled.')
    configured = configure_chat()
    if not configured:
        return 1
    token, chat_id = configured
    try:
        notifier = ReplayNotifier(token, chat_id, args.sent_history, args.cooldown)
    except RuntimeError as exc:
        print(str(exc))
        return 1
    # Bind first; old serve.py MUST be stopped (same port).
    try:
        server = ThreadingHTTPServer(('127.0.0.1', args.port), handler(Path(args.state)))
    except OSError:
        print(f'Khong mo duoc cong {args.port}. Dung serve.py cu (Ctrl+C) truoc.')
        return 1
    test = telegram_call(token, 'sendMessage', {'chat_id': chat_id,
        'text': '✅ WiFi Fall Monitor: Kết nối Telegram thành công. Đây là tin nhắn kiểm tra, không phải cảnh báo ngã.'})
    if not test or not test.get('ok'):
        print('Không gửi được tin kiểm tra kết nối Telegram.')
        server.server_close()
        return 1
    print('Telegram: đã gửi tin kiểm tra kết nối; xác nhận trên điện thoại.', flush=True)
    stop = threading.Event()
    worker = threading.Thread(target=watch_latest,
                              args=(args.state, notifier, stop), daemon=True)
    worker.start()
    print(f'AI API: http://127.0.0.1:{args.port}/api/prediction/latest', flush=True)
    print('Flutter van su dung API_BASE_URL=http://127.0.0.1:8000', flush=True)
    print('Ctrl+C để dừng; Bot Token không được lưu.', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nĐã dừng API + Telegram sender.', flush=True)
    finally:
        stop.set()
        server.server_close()
        worker.join(timeout=2)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
