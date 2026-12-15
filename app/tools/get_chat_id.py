"""Run locally only: py -3 tools/get_chat_id.py; never share bot token."""
from getpass import getpass
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
import json


def main():
    token = getpass('Nhập Bot Token (ẩn): ').strip()
    if not token or ':' not in token:
        print('Bot Token không hợp lệ.')
        return
    request = Request(
        f'https://api.telegram.org/bot{token}/getUpdates',
        headers={'Content-Type': 'application/json'},
        data=b'{"limit":100,"timeout":0}', method='POST')
    try:
        with urlopen(request, timeout=10) as response:
            content = json.load(response)
        if not content.get('ok'):
            print('Telegram không chấp nhận Bot Token.')
            return
        seen = {}
        for update in content.get('result', []):
            item = update.get('message') or update.get('edited_message') or {}
            chat = item.get('chat') or {}
            if 'id' in chat:
                seen[chat['id']] = chat.get('title') or chat.get('first_name') or 'Chat'
        if not seen:
            print('Chưa có chat. Hãy gửi /start hoặc hi cho bot trong Telegram rồi chạy lại.')
        else:
            for chat_id, name in seen.items():
                print(f'TELEGRAM_CHAT_ID = {chat_id} ({name})')
    except HTTPError as error:
        print(f'Telegram trả HTTP {error.code}; kiểm tra token hoặc webhook.')
    except (URLError, TimeoutError, OSError):
        print('Lỗi mạng khi kết nối Telegram.')


if __name__ == '__main__':
    main()
