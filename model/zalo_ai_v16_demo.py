"""WiFi Fall Monitor: notify a Zalo Bot chat for EACH NEW v16 REPLAY fall publish.

Uses the official Zalo Bot API: https://docs.zaloplatforms.com/docs/BOT/
Run separately from your existing Python server/Telegram. No web port needed.
Existing state/latest.json is intentionally ignored at startup. No LIVE claims.
Bot Token is typed into the terminal, not stored in files.
Python standard library only.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BASE = "https://bot-api.zaloplatforms.com/bot"


def api(token: str, method: str, payload=None, *, timeout=12):
    url = f"{BASE}{token}/{method}"
    request = Request(
        url,
        data=json.dumps(payload or {}, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as exc:
        # Avoid exception URL: Bot Token is embedded in it!
        print(f"[ZALO] API HTTP {exc.code}; kiem tra bot/quyen/chat.", flush=True)
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        # Do not print exc or full URL: the secret bot token appears in the URL.
        kind = type(exc).__name__
        if isinstance(exc, (TimeoutError,)) or "timeout" in str(getattr(exc, "reason", "")).lower():
            print(f"[ZALO] API {method}: timeout (qua thoi gian cho).", flush=True)
        else:
            print(f"[ZALO] API {method}: loi ket noi ({kind}); kiem tra mang/DNS/TLS.", flush=True)
    return None


def chat_ids_from_updates(obj):
    """Handle updates enveloped as a list, or a single result event."""
    root = obj.get("result", []) if isinstance(obj, dict) else []
    if isinstance(root, dict):
        events = [root]
    elif isinstance(root, list):
        events = root
    else:
        events = []
    found = {}
    for event in events:
        if not isinstance(event, dict):
            continue
        if isinstance(event.get("result"), dict):
            event = event["result"]
        message = event.get("message", {})
        if not isinstance(message, dict):
            continue
        chat = message.get("chat", {})
        if isinstance(chat, dict) and chat.get("id") is not None:
            found[str(chat["id"])] = chat
    return found


def configure():
    print("=== ZALO BOT -> AI v16 DEMO/REPLAY ===")
    print("Tren Zalo: mo Bot WiFi Fall Monitor va gui /start hoac hi.")
    print("Khong dan Token vao ChatGPT, GitHub hoac file ma nguon.")
    # User requested visible typing. Never log or persist the token.
    print("[CANH BAO] Token se HIEN tren Terminal. Khong chup anh/man hinh khi dang nhap.")
    token = input("Nhap Zalo Bot Token (hien): ").strip()
    if not token or any(c.isspace() for c in token) or "/" in token:
        print("Token rong/khong hop le.")
        return None
    me = api(token, "getMe")
    if not isinstance(me, dict) or not me.get("ok"):
        print("Bot chua xac thuc duoc. Kiem tra Token tu Zalo Bot Manager.")
        return None
    print("Zalo Bot: da xac nhan token.")
    info = api(token, "getWebhookInfo", {})
    if isinstance(info, dict) and info.get("ok"):
        webhook = info.get("result", {})
        webhook_url = webhook.get("url") if isinstance(webhook, dict) else None
        if webhook_url:
            print("[ZALO] Bot DANG BAT WEBHOOK: getUpdates khong hoat dong cung luc.")
            print("Neu khong co he thong khac dang dung webhook, hay tat webhook truoc khi chay local.")
            print("Tai lieu: https://docs.zaloplatforms.com/docs/BOT/apis/deleteWebhook")
            return None
        print("[ZALO] Webhook: chua bat; su dung getUpdates local.")
    for attempt in range(4):
        # Official docs: 'timeout' is a string. Avoid timeout=0 and the
        # API's default 30s polling with only a 12s HTTP client timeout.
        updates = api(token, "getUpdates", {"timeout": "3"}, timeout=12)
        if not isinstance(updates, dict) or not updates.get("ok"):
            if isinstance(updates, dict):
                print(f"[ZALO] getUpdates tra ve ok=false; error_code={updates.get('error_code', 'khong ro')}.")
            print("Khong lay duoc getUpdates. Bot token da xac thuc; kiem tra webhook, mang va timeout.")
            return None
        chats = chat_ids_from_updates(updates)
        if chats:
            options = list(chats.items())
            print("Cac cuoc tro chuyen tu tin nhan gui den Bot:")
            for i, (_, chat) in enumerate(options, 1):
                kind = chat.get("chat_type", chat.get("type", "unknown"))
                print(f"  {i}. Chat ({kind})")
            while True:
                choice = input("Chon so thu tu chat nhan canh bao DEMO: ").strip()
                if choice.isdigit() and 1 <= int(choice) <= len(options):
                    return token, options[int(choice) - 1][0]
                print("Hay chon so thu tu hop le.")
        if attempt < 3:
            input("Chua thay chat. Gui 'hi' cho Bot tren Zalo, sau do nhan Enter...")
    print("Khong tim duoc chat, dung chuong trinh.")
    return None


def valid_fresh_replay_fall(item, *, now=None):
    if not isinstance(item, dict):
        return False
    if (item.get("source") != "replay" or item.get("model_version") != "v16"
            or type(item.get("prediction")) is not int or item["prediction"] != 1):
        return False
    if not item.get("capture_file") or not item.get("device_id"):
        return False
    try:
        ts = datetime.fromisoformat(item["timestamp"].replace("Z", "+00:00"))
        if ts.tzinfo is None:
            return False
        age = ((now or datetime.now(timezone.utc)) - ts).total_seconds()
        return -5 <= age <= 60
    except (ValueError, TypeError, KeyError, AttributeError):
        return False


def publication_key(item):
    """One notification per fresh published inference, not per CSV file.

    infer_v16_replay.py intentionally reuses event_id for the same capture,
    but creates a new UTC timestamp on each inference execution. Use both so
    rerunning the same CSV sends again without re-sending the same publish.
    """
    raw = "|".join(str(item.get(k, "")) for k in (
        "model_version", "device_id", "node_id", "event_id", "timestamp"))
    return "publish:" + sha256(raw.encode("utf-8")).hexdigest()


def message(item):
    try:
        score = f"{float(item['fall_probability']) * 100:.2f}%"
    except (ValueError, TypeError, KeyError):
        score = "khong co"
    return ("🧪 [DEMO/REPLAY] WIFI FALL MONITOR — PHÁT HIỆN NGÃ\n"
            f"Thiết bị: {item['device_id']}\n"
            f"File CSI: {item['capture_file']}\n"
            f"Model: AI {item['model_version']}\n"
            f"Điểm phát hiện: {score}\n"
            f"Thời điểm dự đoán: {item['timestamp']}\n"
            "⚠️ Dữ liệu CSI đã thu và phát lại; KHÔNG PHẢI sự cố LIVE. "
            "Hệ thống chỉ phục vụ nghiên cứu và demo.")


class Watcher:
    def __init__(self, token, chat_id, history_path, *, call=api):
        self.token = token
        self.chat_id = chat_id
        self.history_path = Path(history_path)
        self.call = call
        self.sent = self._load_history()

    def _load_history(self):
        try:
            value = json.loads(self.history_path.read_text(encoding="utf-8"))
            if not isinstance(value, dict) or not isinstance(value.get("sent"), list):
                raise ValueError("bad history")
            return set(map(str, value["sent"]))
        except FileNotFoundError:
            return set()
        except (ValueError, OSError):
            raise RuntimeError("Loi file chong gui trung Zalo; dung an toan.")

    def _save_history(self):
        self.history_path.parent.mkdir(exist_ok=True, parents=True)
        temp = self.history_path.with_suffix(".tmp")
        temp.write_text(json.dumps({"sent": sorted(self.sent)}, ensure_ascii=False), encoding="utf-8")
        temp.replace(self.history_path)

    def inspect(self, item, *, now=None):
        if not valid_fresh_replay_fall(item, now=now):
            return "SKIP: chi gui ngã v16 REPLAY moi (<= 60s)"
        key = publication_key(item)
        if key in self.sent:
            return "SKIP: da gui cho LAN PUBLISH nay"
        result = self.call(self.token, "sendMessage", {"chat_id": self.chat_id, "text": message(item)})
        if not isinstance(result, dict) or not result.get("ok"):
            return "ERROR: Zalo chua xac nhan gui tin"
        self.sent.add(key)
        self._save_history()
        return "SENT: Zalo DEMO/REPLAY - " + str(item.get("capture_file", "?"))


def watch(path, watcher, *, interval=1):
    path = Path(path)
    try:
        last = sha256(path.read_bytes()).hexdigest()
    except OSError:
        last = None
    print("Moi lan PUBLISH nga v16 REPLAY moi se gui 1 tin Zalo (khong cooldown theo file).")
    print("Dang theo doi state/latest.json. Bo qua du doan da co truoc khi khoi dong.")
    print("Giu Terminal nay mo; Ctrl+C de dung.")
    while True:
        time.sleep(interval)
        try:
            raw = path.read_bytes()
            digest = sha256(raw).hexdigest()
            if digest == last:
                continue
            item = json.loads(raw.decode("utf-8"))
            last = digest
            print("[ZALO] " + watcher.inspect(item), flush=True)
        except (FileNotFoundError, ValueError, UnicodeError, OSError):
            continue
        except Exception as exc:
            print(f"[ZALO] Watcher error: {type(exc).__name__}", flush=True)


def main():
    p = argparse.ArgumentParser(description="Zalo Bot AI v16 REPLAY alert; independent of Flutter/Telegram")
    p.add_argument("--state", default="state/latest.json")
    p.add_argument("--history", default="state/zalo_v16_demo_sent_events.json")
    p.add_argument("--test-only", action="store_true", help="Gui tin kiem tra, khong theo doi AI")
    p.add_argument("--allow-replay-demo", action="store_true")
    args = p.parse_args()
    if not args.allow_replay_demo:
        p.error("Them --allow-replay-demo de xac nhan chi gui canh bao gia lap REPLAY.")
    config = configure()
    if not config:
        return 1
    token, chat_id = config
    test = api(token, "sendMessage", {
        "chat_id": chat_id,
        "text": "🧪 [DEMO] WiFi Fall Monitor da ket noi Zalo Bot AI v16. DAY KHONG PHAI CANH BAO NGA."})
    if not isinstance(test, dict) or not test.get("ok"):
        print("Zalo chua xac nhan tin ket noi, dung chuong trinh.")
        return 1
    print("PASS: Zalo da xac nhan gui tin ket noi. Kiem tra dien thoai.")
    if args.test_only:
        return 0
    try:
        watcher = Watcher(token, chat_id, args.history)
        watch(args.state, watcher)
    except RuntimeError as exc:
        print(str(exc))
        return 1
    except KeyboardInterrupt:
        print("\nDa dung theo doi Zalo.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
