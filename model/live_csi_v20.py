#!/usr/bin/env python3
"""Hardware capture (UDP collector) -> AI v20 inference -> optional LIVE test event.

This is sequential session-by-session acquisition, NOT continuous streaming.
Outputs are research/demo-only; never use them as a certified safety system.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, value):
    path.parent.mkdir(exist_ok=True, parents=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')
    os.replace(temp, path)


def main():
    p = argparse.ArgumentParser(description='ESP32 CSI UDP -> collector -> AI v20, optionally publish LIVE experimental results')
    p.add_argument('--collector', type=Path, default=Path(r'C:\FlutterProjects\FallDetection\firmware\host\collector.py'))
    p.add_argument('--bind', default='0.0.0.0')
    p.add_argument('--port', type=int, default=5005)
    p.add_argument('--node', type=int, choices=(1, 2), default=1)
    p.add_argument('--folder', type=Path, default=Path('captures/live_hardware'))
    p.add_argument('--preview', type=Path, default=Path('state/live_v20_preview.json'))
    p.add_argument('--state', type=Path, default=Path('state/latest.json'))
    p.add_argument('--max-sessions', type=int, default=0, help='0 means keep collecting until Ctrl+C; use 1 for first check')
    p.add_argument('--timeout', type=int, default=65, help='Max seconds per capture; collector normally records ~17s')
    p.add_argument('--publish', action='store_true', help='Publish LIVE experimental predictions to state/latest.json (starts notifications)')
    args = p.parse_args()
    if args.max_sessions < 0 or not 15 <= args.timeout <= 600 or not 1 <= args.port <= 65535:
        p.error('Invalid limits or UDP port')
    collector = args.collector.resolve()
    infer = Path(__file__).resolve().with_name('infer_v20_replay.py')
    if not collector.is_file():
        p.error(f'Collector not found: {collector}')
    if not infer.is_file():
        p.error(f'AI v20 inference missing: {infer}. Place script in CSI_AI_Starter.')
    args.folder.mkdir(parents=True, exist_ok=True)
    print('HARDWARE CSI v20 — consecutive capture windows, not gapless streaming', flush=True)
    print(f'UDP {args.bind}:{args.port}; RX{args.node}; collector={collector}', flush=True)
    print('LIVE CSI ENABLED; FCM/Telegram/Zalo senders must already be running.' if args.publish else 'SAFE PREVIEW; no event published and no alerts triggered.', flush=True)
    index = 0
    try:
        while args.max_sessions == 0 or index < args.max_sessions:
            index += 1
            filename = f'RX{args.node}_live_{datetime.now().strftime("%Y%m%d_%H%M%S_%f")}_{index:04d}.csv'
            output = args.folder / filename
            start = utc_now()
            print(f'\n[CAPTURE {index}] Recording {filename}', flush=True)
            cmd = [sys.executable, str(collector), '--bind', args.bind, '--port', str(args.port),
                   '--out', str(output), '--countdown', '0']
            try:
                r = subprocess.run(cmd, check=False, timeout=args.timeout)
            except subprocess.TimeoutExpired:
                print(f'[CAPTURE {index}] Timeout after {args.timeout}s, skipping', file=sys.stderr, flush=True)
                continue
            except OSError as exc:
                print(f'[CAPTURE {index}] Collector failed to start: {exc}', file=sys.stderr, flush=True)
                return 2
            finish = utc_now()
            if r.returncode != 0 or not output.is_file() or output.stat().st_size < 100:
                print(f'[CAPTURE {index}] Missing/empty/failed CSV (exit={r.returncode}); no prediction', file=sys.stderr, flush=True)
                continue
            if output.stat().st_size > 20 * 1024 * 1024:
                print(f'[CAPTURE {index}] CSV > 20 MiB, skipping', file=sys.stderr, flush=True)
                continue
            command = [sys.executable, str(infer), '--csv', str(output.resolve()), '--node', str(args.node),
                       '--out', str(args.preview.resolve())]
            print(f'[INFER {index}] AI v20 PREVIEW...', flush=True)
            # Never use --publish in the REPLAY inference script. LIVE publishing
            # must be based only on a successful hardware collector session.
            try:
                done = subprocess.run(command, check=False, timeout=120)
            except subprocess.TimeoutExpired:
                print(f'[INFER {index}] AI timeout, no event published', file=sys.stderr, flush=True)
                continue
            if done.returncode != 0:
                print(f'[INFER {index}] AI failed (exit={done.returncode}); no event published', file=sys.stderr, flush=True)
                continue
            try:
                event = json.loads(args.preview.read_text(encoding='utf-8'))
                if event.get('model_version') != 'v20' or event.get('prediction') not in (0, 1):
                    raise ValueError('Unexpected model/prediction')
                if Path(event.get('capture_file', '')).name != filename:
                    raise ValueError('Prediction output does not match collected file')
                if not (0 <= float(event.get('fall_probability')) <= 1):
                    raise ValueError('Invalid fall_probability')
                if int(event.get('quality', {}).get('rows', 0)) < 10:
                    raise ValueError('Insufficient CSI rows')
            except (OSError, ValueError, KeyError, TypeError) as exc:
                print(f'[INFER {index}] Invalid prediction: {exc}; no event published', file=sys.stderr, flush=True)
                continue
            event.update({
                'source': 'live',
                'timestamp': utc_now(),
                'event_id': str(uuid.uuid4()),
                'capture_file': filename,
                'capture_mode': 'esp32_udp_window_experimental',
                'capture_started_at': start,
                'capture_finished_at': finish,
                'system_note': 'Research prototype, not a certified emergency system',
            })
            print(f'[RESULT {index}] prediction={event["prediction"]}, p_fall={event["fall_probability"]:.4f}, source=live', flush=True)
            if args.publish:
                atomic_json(args.state, event)
                print(f'[PUBLISHED] {args.state} — LIVE CSI', flush=True)
                # One second is needed by existing bot watchers; there will also
                # be ~17 seconds of capture before the next publication.
                time.sleep(2.0)
            else:
                atomic_json(args.preview, event)
                print(f'[PREVIEW ONLY] {args.preview}', flush=True)
    except KeyboardInterrupt:
        print('\nStopped hardware live test.', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
