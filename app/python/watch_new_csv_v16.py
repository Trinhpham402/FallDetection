#!/usr/bin/env python3
"""Demo-only: process NEW, COMPLETELY COPIED .csv captures from captures/incoming.

This watches recorded CSI files, NOT live UDP. Each successful capture is passed to the
existing infer_v16_replay.py --csv ... --publish. No training or model change.
"""
from __future__ import annotations
import argparse
from pathlib import Path
import subprocess
import sys
import time


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--folder',type=Path,default=Path('captures/incoming'))
    p.add_argument('--node',type=int,choices=[1,2],default=1)
    p.add_argument('--poll',type=float,default=1)
    args=p.parse_args()
    if not 0.5 <= args.poll <= 30:
        p.error('--poll must be 0.5..30')
    script=Path(__file__).resolve().parent/'infer_v16_replay.py'
    if not script.exists():
        p.error('Place watch_new_csv_v16.py alongside infer_v16_replay.py in CSI_AI_Starter')
    args.folder.mkdir(parents=True,exist_ok=True)
    # Ignore existing files to avoid accidental historical replay on startup.
    done={f.resolve() for f in args.folder.glob('*.csv')}
    sizes={}
    print(f'Watching {args.folder.resolve()} (only NEW *.csv; existing files ignored).',flush=True)
    print('Copy a completely recorded file to this folder. Source is REPLAY, not LIVE.',flush=True)
    while True:
        try:
            for f in sorted(args.folder.glob('*.csv')):
                if f.resolve() in done:
                    continue
                stat=f.stat()
                current=(stat.st_size,stat.st_mtime_ns)
                previous=sizes.get(f.resolve())
                sizes[f.resolve()]=current
                # Require unchanged file in two scans plus >2 s since last write.
                if previous!=current or time.time_ns()-stat.st_mtime_ns<2_000_000_000:
                    continue
                if stat.st_size < 5000:
                    print(f'[CSI] Reject too small {f.name}',flush=True)
                    done.add(f.resolve())
                    continue
                print(f'[CSI] New completed capture: {f.name}. Running AI v16...',flush=True)
                cmd=[sys.executable,str(script),'--csv',str(f.resolve()),'--node',str(args.node),'--publish']
                code=subprocess.run(cmd,check=False).returncode
                print(f'[CSI] {f.name}: {"PUBLISHED" if code==0 else "INFERENCE FAILED"}',flush=True)
                done.add(f.resolve())  # Don't loop endlessly over malformed captures.
            time.sleep(args.poll)
        except KeyboardInterrupt:
            print('Stopped CSV inbox watcher.',flush=True)
            return 0
        except OSError as e:
            print(f'Filesystem error: {e}',file=sys.stderr,flush=True)
            time.sleep(2)


if __name__=='__main__':
    sys.exit(main())
