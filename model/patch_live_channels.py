#!/usr/bin/env python3
"""Conservatively extend existing v20 Telegram/Zalo demo senders to live TEST events.

Do NOT apply without having validated the hardware CSV pipeline first.
Backups are created next to the originals. A mismatch aborts before any changes.
"""
import argparse
import ast
from datetime import datetime
import os
from pathlib import Path


def once(source, old, new, note):
    count = source.count(old)
    if count == 1:
        return source.replace(old, new, 1), True
    if count == 0 and new in source:
        return source, False
    raise ValueError(f'Unexpected code for {note} (matches={count}); no changes applied')


TG_FN = '''\n\ndef live_message(item):
    try:
        percent = f'{float(item["fall_probability"]) * 100:.2f}%'
    except (TypeError, ValueError, KeyError):
        percent = 'khong co'
    return (f"⚠️ [LIVE THỬ NGHIỆM] AI {item.get('model_version', 'v20')} PHÁT HIỆN NGÃ\\n"
            f"Thiết bị: {item.get('device_id', '?')}\\n"
            f"File CSI thu từ ESP32: {item.get('capture_file', '?')}\\n"
            f"Điểm mô hình: {percent}\\n"
            f"Thời điểm xử lý: {item.get('timestamp', '?')}\\n"
            "⚠️ Kết quả AI thử nghiệm, cần kiểm chứng trực tiếp. Không phải hệ thống cảnh báo an toàn đã kiểm định.")
'''

ZALO_FN = '''\n\ndef live_message(item):
    try:
        percent = f'{float(item["fall_probability"]) * 100:.2f}%'
    except (TypeError, ValueError, KeyError):
        percent = 'khong co'
    return (f"⚠️ [LIVE THỬ NGHIỆM] WIFI FALL MONITOR — PHÁT HIỆN NGÃ\\n"
            f"Thiết bị: {item.get('device_id', '?')}\\n"
            f"File CSI thu từ ESP32: {item.get('capture_file', '?')}\\n"
            f"Model: AI {item.get('model_version', 'v20')}\\n"
            f"Điểm mô hình: {percent}\\n"
            f"Thời điểm xử lý: {item.get('timestamp', '?')}\\n"
            "⚠️ Kết quả AI nghiên cứu, cần kiểm chứng trực tiếp; không thay thế giám sát an toàn.")
'''


def patch_telegram(s):
    if "item.get('model_version') not in ('v16', 'v20')" not in s:
        raise ValueError('Telegram does not yet support v20; run earlier v20 patch first')
    s, a = once(s,"item.get('source') != 'replay'", "item.get('source') not in ('replay', 'live')", 'Telegram source validation')
    old = "{'chat_id': self.chat_id, 'text': demo_message(item)}"
    new = "{'chat_id': self.chat_id, 'text': live_message(item) if item.get('source') == 'live' else demo_message(item)}"
    s, b = once(s,old,new,'Telegram message route')
    if 'def live_message(item):' not in s:
        s, c = once(s,'\nclass ReplayNotifier:',TG_FN+'\nclass ReplayNotifier:','Telegram live message insertion')
    else:
        c = False
    return s,a or b or c


def patch_zalo(s):
    if 'item.get("model_version") not in ("v16", "v20")' not in s:
        raise ValueError('Zalo does not yet support v20; run earlier v20 patch first')
    s, a = once(s,'item.get("source") != "replay"','item.get("source") not in ("replay", "live")','Zalo source validation')
    old = '{"chat_id": self.chat_id, "text": message(item)}'
    new = '{"chat_id": self.chat_id, "text": live_message(item) if item.get("source") == "live" else message(item)}'
    s, b = once(s,old,new,'Zalo message route')
    if 'def live_message(item):' not in s:
        s, c = once(s,'\nclass Watcher:', ZALO_FN+'\nclass Watcher:','Zalo live message insertion')
    else:
        c = False
    return s,a or b or c


def main():
    p=argparse.ArgumentParser(description='Add source=live experimental support to already-v20-compatible Zalo/Telegram senders')
    p.add_argument('--root',type=Path,default=Path(r'C:\FlutterProjects\CSI_AI_Starter'))
    p.add_argument('--apply',action='store_true',help='Backup and update; without flag, inspect only')
    args=p.parse_args()
    changed=[]
    for filename,fn in [('serve_v16_telegram_demo.py',patch_telegram),('zalo_ai_v16_fixed408.py',patch_zalo)]:
        path=args.root/filename
        if not path.is_file():
            p.error(f'Missing {path}')
        original=path.read_text(encoding='utf-8')
        try:
            updated,yes=fn(original)
            ast.parse(updated,filename=str(path))
        except (ValueError,SyntaxError) as e:
            p.error(f'{filename}: {e}')
        changed.append((path,original,updated,yes))
    print('OK — Telegram/Zalo source compatible with the LIVE experimental patch.')
    if not args.apply:
        print('DRY RUN only. Use --apply after checking hardware PREVIEW.')
        return 0
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S')
    for path,original,updated,yes in changed:
        if yes:
            backup=path.with_name(path.name+'.before_live_'+stamp+'.bak')
            backup.write_text(original,encoding='utf-8')
            print('Backup:',backup)
    for path,original,updated,yes in changed:
        if yes:
            tmp=path.with_name(path.name+'.live_tmp')
            tmp.write_text(updated,encoding='utf-8')
            os.replace(tmp,path)
            print('Updated:',path)
    print('DONE. Restart FCM / Telegram / Zalo exactly once each.')
    return 0

if __name__=='__main__':
    raise SystemExit(main())
