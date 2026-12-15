"""WiFi Fall Monitor - existing Bài 4 mock API + optional Telegram demo alerts.

Routes unchanged:
  GET /health
  GET /prediction
  GET /prediction?value=0|1

Telegram is DISABLED by default. No AI inference. Do not expose this server
on the public Internet: demo GETs may generate mock alerts when enabled.
"""

from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import queue
import random
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen


class FallAlertGate:
    """Emit at most one alert per transition 0 -> 1 and per cooldown period."""

    def __init__(self, cooldown_seconds=60, clock=time.monotonic):
        self.cooldown_seconds = max(0, float(cooldown_seconds))
        self.clock = clock
        self._previous = 0
        self._last_alert = float('-inf')
        self._lock = threading.Lock()

    def observe(self, value):
        if value not in (0, 1):
            raise ValueError('Prediction must be 0 or 1')
        with self._lock:
            now = self.clock()
            transition_to_fall = value == 1 and self._previous != 1
            self._previous = value
            if transition_to_fall and now - self._last_alert >= self.cooldown_seconds:
                self._last_alert = now
                return True
            return False


def alert_message(payload):
    """Telegram message must visibly identify mock data as simulation."""
    return (
        '🚨 CẢNH BÁO TÉ NGÃ - MÔ PHỎNG\n'
        'Thiết bị: ROOM-01 | Phòng giám sát 01\n'
        f"Thời gian: {payload['timestamp']}\n"
        'Trạng thái: NGÃ (1)\n'
        'Nguồn: API MOCK (KHÔNG PHẢI AI THẬT)\n'
        '⚠️ Tin nhắn thử nghiệm, không phải cảnh báo an toàn thực tế.'
    )


class TelegramDispatcher:
    """Send notifications on a worker so 5s Flutter polling never blocks."""

    def __init__(self, token, chat_id):
        if not token or not chat_id:
            raise ValueError('Telegram token and chat ID are both required')
        self._token = token
        self._chat_id = str(chat_id)
        self._messages = queue.Queue(maxsize=10)
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()

    def enqueue(self, payload):
        try:
            self._messages.put_nowait(alert_message(payload))
            return True
        except queue.Full:
            print('[TELEGRAM] Hàng đợi đầy, không gửi cảnh báo demo.', flush=True)
            return False

    def _run(self):
        while True:
            message = self._messages.get()
            try:
                body = json.dumps({
                    'chat_id': self._chat_id,
                    'text': message,
                }, ensure_ascii=False).encode('utf-8')
                request = Request(
                    f'https://api.telegram.org/bot{self._token}/sendMessage',
                    data=body,
                    headers={'Content-Type': 'application/json'},
                    method='POST',
                )
                with urlopen(request, timeout=6) as response:
                    result = json.load(response)
                if result.get('ok'):
                    print('[TELEGRAM] Đã gửi cảnh báo mô phỏng.', flush=True)
                else:
                    print('[TELEGRAM] API không xác nhận gửi thành công.', flush=True)
            except HTTPError as error:
                # Never print error URL: it contains the bot token.
                print(f'[TELEGRAM] HTTP {error.code}; kiểm tra Bot Token và Chat ID.', flush=True)
            except (URLError, TimeoutError, OSError, ValueError) as error:
                # Never print URL/details: urllib error strings may contain a token.
                print(f'[TELEGRAM] Không gửi được ({type(error).__name__}).', flush=True)
            finally:
                self._messages.task_done()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        uri = urlsplit(self.path)
        if uri.path == '/health':
            return self.json_response(200, {'status': 'ok', 'source': 'api_mock'})
        if uri.path != '/prediction':
            return self.json_response(404, {'error': 'not found'})

        query = parse_qs(uri.query, keep_blank_values=True)
        if any(key != 'value' for key in query):
            return self.json_response(400, {'error': 'unknown parameter'})
        if 'value' not in query:
            value = random.randint(0, 1)
        elif len(query['value']) == 1 and query['value'][0] in ('0', '1'):
            value = int(query['value'][0])
        else:
            return self.json_response(400, {'error': 'value must be 0 or 1'})

        payload = {
            'prediction': value,
            'label': 'fall' if value == 1 else 'normal',
            'timestamp': datetime.now().astimezone().isoformat(timespec='seconds'),
            'source': 'api_mock',
        }
        # Existing test server runs without notifier; normal mock API is unchanged.
        gate = getattr(self.server, 'fall_alert_gate', None)
        sender = getattr(self.server, 'telegram_dispatcher', None)
        if sender is not None and gate is not None and gate.observe(value):
            sender.enqueue(payload)
        return self.json_response(200, payload)

    def json_response(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(data)


def run_server(host=None, port=None, token=None, chat_id=None):
    host = host or os.environ.get('FALL_API_HOST', '127.0.0.1')
    port = int(port if port is not None else os.environ.get('FALL_API_PORT', '8000'))
    token = token or os.environ.get('TELEGRAM_BOT_TOKEN')
    chat_id = chat_id or os.environ.get('TELEGRAM_CHAT_ID')
    server = ThreadingHTTPServer((host, port), Handler)
    if token and chat_id:
        sender = TelegramDispatcher(token, chat_id)
        server.fall_alert_gate = FallAlertGate(
            cooldown_seconds=int(os.environ.get('FALL_ALERT_COOLDOWN', '60'))
        )
        server.telegram_dispatcher = sender
        print('Telegram: ENABLED, mock fall events only; cooldown 60s default.', flush=True)
    else:
        print('Telegram: DISABLED (set token + chat ID to enable).', flush=True)
    print(f'API MOCK http://{host}:{port} (LOCAL DEMO ONLY)', flush=True)
    print('GET /health /prediction /prediction?value=0 /prediction?value=1', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nĐã dừng Backend.', flush=True)
    finally:
        server.server_close()


if __name__ == '__main__':
    run_server()
