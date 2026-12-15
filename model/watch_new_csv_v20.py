"""Optional automatic v20 CSV watcher; process ONLY new, fully written CSV files.

Stop the older watch_new_csv_v16.py if using this program to avoid two models
racing to write state/latest.json.
"""
import argparse
import subprocess
import sys
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description='Watch NEW CSI CSVs and call infer_v20_replay.py')
    parser.add_argument('--folder', type=Path, default=Path('captures/incoming'))
    parser.add_argument('--node', type=int, choices=[1,2], default=1)
    parser.add_argument('--interval', type=float, default=1.0)
    parser.add_argument('--stable-seconds', type=float, default=2.0)
    parser.add_argument('--publish', action='store_true', help='Required to send new v20 predictions to FCM/Telegram/Zalo')
    args=parser.parse_args()
    if not .2 <= args.interval <= 30 or not 1 <= args.stable_seconds <= 60:
        parser.error('interval and stable-seconds out of range')
    args.folder.mkdir(parents=True,exist_ok=True)
    seen = {p.resolve() for p in args.folder.glob('*.csv')}
    pending = {}
    print(f'Watching {args.folder.resolve()} (ONLY new *.csv; existing ignored).',flush=True)
    if not args.publish:
        print('PREVIEW mode (no FCM/Telegram/Zalo). Add --publish for alerts.',flush=True)
    try:
        while True:
            now = time.monotonic()
            for path in sorted(args.folder.glob('*.csv')):
                rp=path.resolve()
                if rp in seen:
                    continue
                try:
                    st=path.stat()
                    sig=(st.st_size,st.st_mtime_ns)
                except OSError:
                    continue
                previous=pending.get(rp)
                if previous is None or previous[0] != sig:
                    pending[rp]=(sig,now)
                    continue
                if now-previous[1] < args.stable_seconds:
                    continue
                if not st.st_size:
                    continue
                cmd=[sys.executable,str(Path(__file__).with_name('infer_v20_replay.py')),'--csv',str(rp),'--node',str(args.node)]
                if args.publish:
                    cmd.append('--publish')
                print('V20 CSV:',rp.name,flush=True)
                r=subprocess.run(cmd,check=False,cwd=Path.cwd())
                if r.returncode:
                    print(f'V20 infer failed for {rp.name}: code {r.returncode}. Not publishing.',flush=True)
                else:
                    print('V20 inference completed:',rp.name,flush=True)
                seen.add(rp)
                pending.pop(rp,None)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print('Stopped v20 watcher.',flush=True)

if __name__=='__main__':
    main()
