"""Safely allow BOTH v16 and v20 REPLAY events in existing FCM/Telegram/Zalo senders.

Does not alter credentials, network endpoints, or any Flutter/AI model files.
Make independent .bak snapshots in the AI project before changes.
"""
import argparse
import ast
from datetime import datetime
from pathlib import Path


def change_once(text, old, new, description):
    if old in text:
        if text.count(old) != 1:
            raise RuntimeError(f'Unexpected duplicate {description}: {text.count(old)}')
        return text.replace(old, new, 1), True
    if new in text:
        return text, False
    raise RuntimeError(f'Source version differs; {description} was not found. Nothing will be modified.')


def patch_fcm(text):
    text, a = change_once(
        text,"if data.get('model_version') != 'v16':",
        "if data.get('model_version') not in ('v16', 'v20'):",'FCM model guard')
    text, b = change_once(text, "model='v16',", "model=str(data.get('model_version')),", 'FCM model field')
    # Optional cosmetic log label; do not fail if rich patch changed it.
    text = text.replace('Sent {alert.source.upper()} v16 fall', 'Sent {alert.source.upper()} {alert.model} fall')
    return text, a or b


def patch_telegram(text):
    text, a = change_once(
        text,"item.get('model_version') != 'v16'",
        "item.get('model_version') not in ('v16', 'v20')",'Telegram model guard')
    msg_old = '"🧪 [DEMO/REPLAY] AI v16 PHÁT HIỆN NGÃ (THỬ NGHIỆM)\\n"'
    msg_new = 'f"🧪 [DEMO/REPLAY] AI {item[\'model_version\']} PHÁT HIỆN NGÃ (THỬ NGHIỆM)\\n"'
    text, b = change_once(text,msg_old,msg_new,'Telegram message model label')
    # These strings are only log texts, preserve actual algorithm.
    text=text.replace('NEW v16 REPLAY fall', 'NEW v16/v20 REPLAY fall')
    text=text.replace('chi gui du doan NGA v16 REPLAY moi', 'chi gui du doan NGA v16/v20 REPLAY moi')
    return text, a or b


def patch_zalo(text):
    text, a = change_once(
        text,'item.get("model_version") != "v16"',
        'item.get("model_version") not in ("v16", "v20")','Zalo model guard')
    text=text.replace('chi gui ngã v16 REPLAY moi', 'chi gui ngã v16/v20 REPLAY moi')
    return text, a


def main():
    p=argparse.ArgumentParser(description='Add model_version v20 support to existing alert programs (dry-run by default)')
    p.add_argument('--root',type=Path,default=Path(r'C:\FlutterProjects\CSI_AI_Starter'))
    p.add_argument('--apply',action='store_true',help='After successful inspection, backup and apply all patches')
    p.add_argument('--dry-run',action='store_true',help='Only inspect; do not change any files')
    args=p.parse_args()
    if args.apply and args.dry_run:
        p.error('Choose --apply OR --dry-run, not both')
    changes=[]
    for name, fn in (
        ('notify_state_fcm_v16.py',patch_fcm),
        ('serve_v16_telegram_demo.py',patch_telegram),
        ('zalo_ai_v16_fixed408.py',patch_zalo)):
        path=args.root/name
        if not path.is_file():
            p.error(f'Missing required sender script: {path}')
        original=path.read_text(encoding='utf-8')
        try:
            updated, changed=fn(original)
            ast.parse(updated,filename=name)
        except (RuntimeError,SyntaxError) as exc:
            p.error(f'{name}: {exc}')
        changes.append((path,original,updated,changed))
    print('OK: FCM, Telegram, Zalo compatible with v16/v20 integration patch.')
    print('Files to update:',*[path.name for path,_,_,changed in changes if changed],sep='\n  ')
    if not args.apply:
        print('DRY RUN: no files changed. Run again with --apply to backup and update.')
        return
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S')
    # Save ALL backups before updating any original.
    for path,original,_,changed in changes:
        if changed:
            backup=path.with_name(path.name+'.backup_before_v20_'+stamp)
            backup.write_text(original,encoding='utf-8')
            print('BACKUP:',backup)
    for path,_,updated,changed in changes:
        if changed:
            path.write_text(updated,encoding='utf-8')
            print('UPDATED:',path.name)
    print('DONE: stop old senders and restart the SAME three commands as before.')

if __name__=='__main__':
    main()
