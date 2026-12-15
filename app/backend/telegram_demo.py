"""Interactive Telegram setup: never saves the bot token to a file.

Run from project root: py -3 backend\\telegram_demo.py
Requires you to message /start to the bot before launching the script.
"""
from getpass import getpass
import json
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from server import run_server


def bot_call(token, method, params=None):
    req = Request(
        f'https://api.telegram.org/bot{token}/{method}',
        data=json.dumps(params or {}, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    try:
        with urlopen(req, timeout=10) as response:
            return json.load(response)
    except HTTPError as exc:
        # Error URL includes token, so do not print it.
        print(f'Telegram trả HTTP {exc.code}. Kiểm tra token hoặc /start.', file=sys.stderr)
    except (URLError, TimeoutError, OSError):
        print('Không kết nối được Telegram. Kiểm tra Internet.', file=sys.stderr)
    return None


def choose_chat(updates):
    chats = {}
    for item in updates:
        message = (item.get('message') or item.get('edited_message') or
                   item.get('channel_post') or {})
        chat = message.get('chat') or {}
        if 'id' in chat:
            chats[str(chat['id'])] = chat
    if not chats:
        return None
    options = list(chats.values())
    print('\nCác cuộc trò chuyện vừa gửi tin cho bot:')
    for ix, chat in enumerate(options, 1):
        name = chat.get('title') or chat.get('first_name') or chat.get('username') or 'Chat'
        print(f"  {ix}. {name} ({chat.get('type', 'unknown')})")
    while True:
        choice = input('Chọn số thứ tự nơi nhận cảnh báo: ').strip()
        if choice.isdigit() and 1 <= int(choice) <= len(options):
            return str(options[int(choice) - 1]['id'])
        print('Vui lòng chọn số hợp lệ.')


def main():
    print('WiFi Fall Monitor - Telegram DEMO')
    print('1. Tạo bot trong @BotFather bằng /newbot')
    print('2. Mở cuộc chat với bot, nhấn Start và gửi /start hoặc hi')
    print('3. Token nhập bên dưới sẽ KHÔNG được lưu vào file.')
    token = getpass('Dán Bot Token (ẩn trên màn hình): ').strip()
    if not token or ':' not in token:
        print('Bot Token không hợp lệ hoặc trống.')
        return 1
    info = bot_call(token, 'getMe')
    if not info or not info.get('ok'):
        print('Bot Token chưa được Telegram xác nhận.')
        return 1
    print(f"Đã nhận bot: @{info.get('result', {}).get('username', '?')}")
    for _ in range(3):
        response = bot_call(token, 'getUpdates', {'limit': 100, 'timeout': 0})
        if response is None:
            return 1
        chat_id = choose_chat(response.get('result', []))
        if chat_id:
            break
        input('Chưa thấy chat. Hãy nhắn /start cho bot trong Telegram, rồi nhấn Enter...')
    else:
        print('Chưa tìm thấy chat. Kiểm tra bot đã nhận /start và chưa dùng webhook.')
        return 1
    test = bot_call(token, 'sendMessage', {
        'chat_id': chat_id,
        'text': '✅ WiFi Fall Monitor: Kết nối Telegram thành công (DEMO).',
    })
    if not test or not test.get('ok'):
        print('Chưa gửi được tin thử. Chưa khởi động Backend.')
        return 1
    print('\nĐã gửi tin kiểm tra. Mở Telegram để xác nhận.')
    print('Backend khởi chạy tại 127.0.0.1:8000. Giữ Terminal này hoạt động.')
    try:
        run_server(host='127.0.0.1', token=token, chat_id=chat_id)
    except OSError:
        print('Không mở được cổng 8000. Dừng backend cũ (Ctrl+C), rồi chạy lại.')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
