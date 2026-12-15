#!/usr/bin/env python3
"""Experimental ESP32 UDP CSI monitor: continuous capture + independent AI inference.

Keep original collector.py and live_csi_v20.py unchanged. The UDP receiver runs
in its own thread and stores all received CSI packets to rotating raw CSV files.
The scheduler reads sliding windows from an in-memory ring buffer and calls the
existing infer_v20_replay.py in a subprocess. By design, delayed inference does
not stop UDP reception and skipped inference windows do not erase RAW history.

This is an EXPERIMENTAL research/demo workflow, NOT an emergency safety device.
"""

from __future__ import annotations

import argparse
from collections import deque
import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import importlib.util
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import uuid


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json_atomic(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f'.{uuid.uuid4().hex}.tmp')
    try:
        temporary.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def write_jsonl(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as stream:
        stream.write(json.dumps(obj, ensure_ascii=False, separators=(',', ':')) + '\n')


def load_collector(path: Path):
    """Use the original ESP32 WCS1/WCS2 parser and exact six-column CSV schema."""
    if not path.is_file():
        raise FileNotFoundError(f'Original collector.py not found: {path}')
    spec = importlib.util.spec_from_file_location('wifi_csi_firmware_collector', path)
    if spec is None or spec.loader is None:
        raise ImportError(f'Unable to import collector.py: {path}')
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    for name in ('parse_datagram', 'CsvWriter'):
        if not hasattr(module, name):
            raise ValueError(f'Collector missing expected API: {name}')
    return module


@dataclass(frozen=True)
class Sample:
    received_mono: float
    received_wall: str
    serial: int
    packet: object


class ContinuousReceiver:
    """The only reader of UDP port 5005. Raw CSV is never deleted."""

    def __init__(self, *, collector, bind: str, port: int, node: int,
                 raw_dir: Path, segment_seconds: float, buffer_seconds: float,
                 max_samples: int, udp_buffer_bytes: int):
        self.collector = collector
        self.bind, self.port, self.node = bind, port, node
        self.raw_dir = raw_dir
        self.segment_seconds = segment_seconds
        self.buffer_seconds = buffer_seconds
        self.max_samples = max_samples
        self.udp_buffer_bytes = udp_buffer_bytes
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.ready_event = threading.Event()
        self.thread = threading.Thread(target=self._run, name='CSI-UDP-receiver', daemon=False)
        self.samples: deque[Sample] = deque()
        self.last_serial = 0
        self.counts = {1: 0, 2: 0}
        self.invalid_datagrams = 0
        self.invalid_first_word = 0
        self.ignored_tx_events = 0
        self.estimated_sequence_gaps = 0
        self.sequence_resets_or_jumps = 0
        self.duplicate_sequences = 0
        self._last_sequence_by_source = {}
        self.receiver_error: str | None = None
        self.started_mono = time.monotonic()
        self.last_packet_mono: float | None = None
        self._raw_stream = None
        self._raw_writer = None
        self._raw_pending_path = None
        self._raw_started_mono = 0.0
        self._raw_serial = 0
        self._raw_last_flush = 0.0
        self.raw_closed = 0

    def start(self):
        self.thread.start()
        if not self.ready_event.wait(5):
            raise RuntimeError('Receiver did not finish initializing UDP socket in 5s')
        if self.receiver_error:
            raise RuntimeError(self.receiver_error)

    def stop(self):
        self.stop_event.set()
        self.thread.join(timeout=8)
        if self.thread.is_alive():
            print('[WARNING] Receiver did not stop after 8s; check disk/network', file=sys.stderr)

    def _open_raw(self, at: float):
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        for _ in range(10):
            self._raw_serial += 1
            name = (f'CSI_raw_{datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")}'
                    f'_{self._raw_serial:05d}.csv.part')
            path = self.raw_dir / name
            try:
                stream = path.open('x', newline='', encoding='utf-8')
                break
            except FileExistsError:
                continue
        else:
            raise RuntimeError('Cannot allocate unique RAW CSV filename')
        self._raw_stream = stream
        self._raw_pending_path = path
        self._raw_writer = self.collector.CsvWriter(stream)
        self._raw_started_mono = at
        self._raw_last_flush = at
        print(f'[RAW] Writing {path} (finalized when rotated/stopped)', flush=True)

    def _close_raw(self):
        if self._raw_stream is None:
            return
        stream, pending = self._raw_stream, self._raw_pending_path
        self._raw_stream = None
        self._raw_writer = None
        self._raw_pending_path = None
        stream.flush()
        stream.close()
        if pending is not None:
            final = pending.with_suffix('')
            if final.exists():
                raise FileExistsError(f'RAW output already exists: {final}')
            pending.rename(final)
            self.raw_closed += 1
            print(f'[RAW] Closed {final} (history retained)', flush=True)

    def _save_raw(self, packet, at: float):
        if self._raw_stream is None:
            self._open_raw(at)
        elif at - self._raw_started_mono >= self.segment_seconds:
            self._close_raw()
            self._open_raw(at)
        self._raw_writer.write(packet)
        if at - self._raw_last_flush >= 1.0:
            self._raw_stream.flush()
            self._raw_last_flush = at

    def _run(self):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, self.udp_buffer_bytes)
                sock.bind((self.bind, self.port))
                sock.settimeout(0.2)
                print(f'[UDP] Listening {self.bind}:{self.port}; RX{self.node}; '
                      f'OS receive buffer={sock.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF)} bytes',
                      flush=True)
                self.ready_event.set()
                while not self.stop_event.is_set():
                    try:
                        data, _addr = sock.recvfrom(65535)
                    except socket.timeout:
                        continue
                    at = time.monotonic()
                    try:
                        packet = self.collector.parse_datagram(data)
                    except ValueError:
                        with self.lock:
                            self.invalid_datagrams += 1
                        continue
                    if packet.protocol == 'WTX1':
                        with self.lock:
                            self.ignored_tx_events += 1
                        continue
                    # Disk writing is synchronous and intentionally preserves
                    # the firmware's exact six-column CSI CSV schema.
                    self._save_raw(packet, at)
                    with self.lock:
                        if packet.csi_seq is not None:
                            key = (packet.node_id, packet.tx_mac)
                            previous = self._last_sequence_by_source.get(key)
                            if previous is not None:
                                delta = (int(packet.csi_seq) - int(previous)) % (2**32)
                                if delta == 0:
                                    self.duplicate_sequences += 1
                                elif 1 < delta <= 1000:
                                    self.estimated_sequence_gaps += delta - 1
                                elif delta > 1000:
                                    self.sequence_resets_or_jumps += 1
                            self._last_sequence_by_source[key] = packet.csi_seq
                        self.counts[packet.node_id] += 1
                        self.invalid_first_word += int(bool(packet.flags & 1))
                        if packet.node_id == self.node:
                            self.last_serial += 1
                            self.last_packet_mono = at
                            self.samples.append(Sample(at, utc_now(), self.last_serial, packet))
                            cutoff = at - self.buffer_seconds
                            while self.samples and self.samples[0].received_mono < cutoff:
                                self.samples.popleft()
                            # Bound memory even under a broken/flooding sender.
                            while len(self.samples) > self.max_samples:
                                self.samples.popleft()
        except Exception as exc:
            self.receiver_error = f'{type(exc).__name__}: {exc}'
            print(f'[FATAL UDP/RAW] {self.receiver_error}', file=sys.stderr, flush=True)
            self.stop_event.set()
            self.ready_event.set()
        finally:
            try:
                self._close_raw()
            except Exception as exc:
                self.receiver_error = f'Unable to finalize RAW: {exc}'
                print(f'[FATAL RAW] {self.receiver_error}', file=sys.stderr, flush=True)
                self.stop_event.set()
            self.ready_event.set()

    def snapshot(self, window_seconds: float) -> tuple[list[Sample], dict]:
        now = time.monotonic()
        with self.lock:
            selected = [s for s in self.samples if s.received_mono >= now - window_seconds]
            stats = {
                'rx1': self.counts[1], 'rx2': self.counts[2],
                'invalid_datagrams': self.invalid_datagrams,
                'invalid_first_word': self.invalid_first_word,
                'ignored_tx_events': self.ignored_tx_events,
                'estimated_sequence_gaps': self.estimated_sequence_gaps,
                'sequence_resets_or_jumps': self.sequence_resets_or_jumps,
                'duplicate_sequences': self.duplicate_sequences,
                'last_packet_age_seconds': None if self.last_packet_mono is None else round(now - self.last_packet_mono, 3),
                'raw_segments_finalized': self.raw_closed,
            }
        return selected, stats


def quality_of(samples: list[Sample], *, min_rows: int, min_span: float,
               max_packet_age: float, max_invalid_fraction: float, now_age: float | None):
    reasons = []
    if len(samples) < min_rows:
        reasons.append(f'only {len(samples)} CSI rows, require {min_rows}')
    span = samples[-1].received_mono - samples[0].received_mono if len(samples) >= 2 else 0.0
    if span < min_span:
        reasons.append(f'window span {span:.2f}s < {min_span:.2f}s')
    if now_age is None or now_age > max_packet_age:
        reasons.append(f'stale CSI: age {now_age}s > {max_packet_age}s')
    macs = {s.packet.tx_mac for s in samples}
    if len(macs) != 1:
        reasons.append(f'expected exactly 1 transmitter MAC, observed {len(macs)}')
    flagged = sum(bool(s.packet.flags & 1) for s in samples)
    flagged_fraction = flagged / len(samples) if samples else 0.0
    timestamp_regressions = sum(
        a.packet.rx_local_us > b.packet.rx_local_us
        for a, b in zip(samples, samples[1:])
    )
    if timestamp_regressions:
        reasons.append(f'firmware timestamp went backward {timestamp_regressions} time(s)')
    if flagged_fraction > max_invalid_fraction:
        reasons.append(f'invalid-first-word fraction {flagged_fraction:.3f} > {max_invalid_fraction}')
    quality = {
        'rows': len(samples),
        'arrival_span_seconds': round(span, 3),
        'rate_hz': round((len(samples) - 1) / span, 2) if span > 0 else 0,
        'unique_macs': len(macs),
        'invalid_first_word_rows': flagged,
        'invalid_first_word_fraction': round(flagged_fraction, 4),
        'firmware_timestamp_regressions': timestamp_regressions,
        'last_packet_age_seconds': now_age,
        'first_packet_received_at': samples[0].received_wall if samples else None,
        'last_packet_received_at': samples[-1].received_wall if samples else None,
    }
    return reasons, quality


def write_window_csv(path: Path, samples: list[Sample], collector):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Unique filenames, full CSV in-place only for inference input. RAW files
    # are independently preserved by the receiver regardless of this artifact.
    with path.open('x', newline='', encoding='utf-8') as stream:
        writer = collector.CsvWriter(stream)
        for item in samples:
            writer.write(item.packet)


def parse_inference(path: Path, *, filename: str):
    obj = json.loads(path.read_text(encoding='utf-8'))
    if obj.get('model_version') != 'v20' or obj.get('prediction') not in (0, 1):
        raise ValueError('Invalid AI version or prediction')
    if Path(str(obj.get('capture_file', ''))).name != filename:
        raise ValueError('AI output is not for the latest CSI window')
    probability = float(obj['fall_probability'])
    if not math.isfinite(probability) or probability < 0 or probability > 1:
        raise ValueError('AI probability out of range')
    if int(obj.get('quality', {}).get('rows', 0)) < 10:
        raise ValueError('Model preprocessor rejected too many samples')
    return obj, probability



class EpisodeGate:
    """One alert per detected fall episode across overlapping CSI windows."""
    def __init__(self, confirm_falls: int, reset_nonfalls: int):
        self.confirm_falls = confirm_falls
        self.reset_nonfalls = reset_nonfalls
        self.armed = True
        self.fall_run = 0
        self.nonfall_run = 0

    def observe(self, prediction: int) -> str:
        if prediction == 1:
            self.fall_run += 1
            self.nonfall_run = 0
            if self.armed and self.fall_run >= self.confirm_falls:
                self.armed = False
                return 'new_fall_episode'
            return 'duplicate_or_pending_fall'
        if prediction == 0:
            self.fall_run = 0
            self.nonfall_run += 1
            if self.nonfall_run >= self.reset_nonfalls:
                self.armed = True
            return 'nonfall_status'
        raise ValueError('EpisodeGate accepts only 0 or 1')


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--collector', type=Path,
                        default=Path(r'C:\FlutterProjects\FallDetection\firmware\host\collector.py'))
    parser.add_argument('--infer', type=Path, default=Path(__file__).resolve().with_name('infer_v20_replay.py'))
    parser.add_argument('--bind', default='0.0.0.0')
    parser.add_argument('--port', type=int, default=5005)
    parser.add_argument('--node', type=int, choices=(1, 2), default=1)
    parser.add_argument('--raw-dir', type=Path, default=Path('captures/live_raw_continuous'))
    parser.add_argument('--window-dir', type=Path, default=Path('captures/live_windows_v20'))
    parser.add_argument('--raw-segment-seconds', type=float, default=300.0)
    parser.add_argument('--window-seconds', type=float, default=17.0)
    parser.add_argument('--step-seconds', type=float, default=3.0)
    parser.add_argument('--buffer-seconds', type=float, default=30.0)
    parser.add_argument('--min-rows', type=int, default=500)
    parser.add_argument('--min-span-seconds', type=float, default=14.0)
    parser.add_argument('--max-packet-age-seconds', type=float, default=2.5)
    parser.add_argument('--max-invalid-fraction', type=float, default=0.10)
    parser.add_argument('--max-samples', type=int, default=20000)
    parser.add_argument('--udp-receive-buffer', type=int, default=4 * 1024 * 1024)
    parser.add_argument('--infer-timeout', type=float, default=120.0)
    parser.add_argument('--max-inferences', type=int, default=0, help='0 = run until Ctrl+C; >0 = stop after this many valid inferences')
    parser.add_argument('--confirm-falls', type=int, default=1, help='Consecutive fall predictions to activate alarm')
    parser.add_argument('--reset-nonfalls', type=int, default=2, help='Consecutive non-fall predictions to re-arm alarm')
    parser.add_argument('--preview', type=Path, default=Path('state/live_v20_continuous_preview.json'))
    parser.add_argument('--state', type=Path, default=Path('state/latest.json'))
    parser.add_argument('--metrics', type=Path, default=Path('state/live_v20_continuous_metrics.jsonl'))
    parser.add_argument('--keep-windows', action='store_true', help='Retain derived sliding-window CSV copies (RAW always retained)')
    parser.add_argument('--publish', action='store_true', help='EXPERIMENTAL: publish event JSON to FCM/Telegram/Zalo watchers')
    return parser


def validate_args(p, args):
    if not 1 <= args.port <= 65535:
        p.error('--port must be in 1..65535')
    if not 0 < args.step_seconds <= 120:
        p.error('--step-seconds must be >0 and <=120')
    if not (0 < args.min_span_seconds < args.window_seconds < args.buffer_seconds):
        p.error('Need 0 < min-span-seconds < window-seconds < buffer-seconds')
    if args.raw_segment_seconds <= 0 or args.min_rows < 10 or args.max_packet_age_seconds <= 0:
        p.error('Invalid capture quality limits')
    if not (0 <= args.max_invalid_fraction <= 1):
        p.error('--max-invalid-fraction must be in 0..1')
    if args.max_samples < args.min_rows or args.max_inferences < 0:
        p.error('Invalid sample/inference count limits')
    if args.confirm_falls < 1 or args.reset_nonfalls < 1 or args.infer_timeout <= 0:
        p.error('Invalid detection or timeout limits')
    if args.udp_receive_buffer <= 0:
        p.error('--udp-receive-buffer must be positive')
    if args.publish and args.preview.resolve() == args.state.resolve():
        p.error('Preview path and LIVE state path must differ')
    if not args.infer.is_file():
        p.error(f'AI inference script not found: {args.infer}')
    if not args.collector.is_file():
        p.error(f'Original collector.py not found: {args.collector}')
    # Never clobber existing raw/window/history due to identical folders.
    if args.raw_dir.resolve() == args.window_dir.resolve():
        p.error('RAW directory and window directory must differ')


def run(args):
    collector = load_collector(args.collector.resolve())
    if args.publish:
        print('[WARNING] LIVE EXPERIMENTAL PUBLISH ENABLED: do not use for emergency decisions', flush=True)
    else:
        print('[SAFE PREVIEW] No state/latest.json modifications and no alerts', flush=True)
    receiver = ContinuousReceiver(
        collector=collector, bind=args.bind, port=args.port, node=args.node,
        raw_dir=args.raw_dir, segment_seconds=args.raw_segment_seconds,
        buffer_seconds=args.buffer_seconds, max_samples=args.max_samples,
        udp_buffer_bytes=args.udp_receive_buffer,
    )
    receiver.start()
    gate = EpisodeGate(args.confirm_falls, args.reset_nonfalls)
    last_used_serial = 0
    inference_index = 0
    last_report = time.monotonic()
    next_tick = time.monotonic() + args.window_seconds
    try:
        while not receiver.stop_event.is_set():
            now = time.monotonic()
            if now - last_report >= 5:
                _, stats = receiver.snapshot(args.window_seconds)
                print(f'[HEALTH] RX1={stats["rx1"]} RX2={stats["rx2"]} '
                      f'invalid={stats["invalid_datagrams"]} gaps~{stats["estimated_sequence_gaps"]} '
                      f'latest_age={stats["last_packet_age_seconds"]}s', flush=True)
                last_report = now
            remaining = next_tick - now
            if remaining > 0:
                receiver.stop_event.wait(min(remaining, 0.25))
                continue
            # Latest-only: NEVER queue or iterate through windows missed while
            # the inference process was busy.
            next_tick = time.monotonic() + args.step_seconds
            samples, rx_stats = receiver.snapshot(args.window_seconds)
            if not samples or samples[-1].serial == last_used_serial:
                print('[SKIP] No fresh RX CSI since previous AI window', flush=True)
                continue
            reasons, window_quality = quality_of(
                samples, min_rows=args.min_rows, min_span=args.min_span_seconds,
                max_packet_age=args.max_packet_age_seconds,
                max_invalid_fraction=args.max_invalid_fraction,
                now_age=rx_stats['last_packet_age_seconds'])
            if reasons:
                print('[SKIP QUALITY] ' + '; '.join(reasons), flush=True)
                continue
            last_used_serial = samples[-1].serial
            inference_index += 1
            filename = (f'RX{args.node}_live_window_{datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")}'
                        f'_{inference_index:05d}.csv')
            window_path = args.window_dir / filename
            result_path = args.preview.with_name(args.preview.stem + f'.work_{uuid.uuid4().hex}.json')
            try:
                write_window_csv(window_path, samples, collector)
                print(f'[INFER {inference_index}] CSI={len(samples)} '
                      f'span={window_quality["arrival_span_seconds"]}s '
                      f'rate={window_quality["rate_hz"]}Hz, AI v20...', flush=True)
                infer_started = time.monotonic()
                try:
                    result = subprocess.run(
                        [sys.executable, str(args.infer.resolve()), '--csv', str(window_path.resolve()),
                         '--node', str(args.node), '--out', str(result_path.resolve())],
                        cwd=str(Path(__file__).resolve().parent),
                        check=False, timeout=args.infer_timeout)
                except subprocess.TimeoutExpired:
                    print('[SKIP AI] Inference timed out; receiver continued receiving CSI', flush=True)
                    continue
                ai_seconds = round(time.monotonic() - infer_started, 3)
                if result.returncode != 0 or not result_path.is_file():
                    print(f'[SKIP AI] Inference exit={result.returncode}, result missing', flush=True)
                    continue
                event, probability = parse_inference(result_path, filename=filename)
                event.update({
                    'source': 'live',
                    'timestamp': utc_now(),
                    'event_id': str(uuid.uuid4()),
                    'capture_file': filename,
                    'capture_mode': 'esp32_udp_continuous_experimental',
                    'capture_started_at': samples[0].received_wall,
                    'capture_finished_at': samples[-1].received_wall,
                    'system_note': 'Research prototype, not a certified safety system',
                    'stream_quality': window_quality,
                    'stream_latency_seconds': round(time.monotonic() - samples[-1].received_mono, 3),
                    'inference_time_seconds': ai_seconds,
                })
                event['fall_probability'] = probability
                pred = event['prediction']
                episode_result = gate.observe(pred)
                publish_reason = episode_result if args.publish else 'preview_mode'
                # Never publish duplicate fall predictions from overlapping
                # windows; non-fall status may still refresh dashboard.
                should_publish = args.publish and episode_result in ('nonfall_status', 'new_fall_episode')
                event['notification_policy'] = publish_reason
                write_json_atomic(args.preview, event)
                if should_publish:
                    write_json_atomic(args.state, event)
                    print(f'[PUBLISHED] {publish_reason}: {args.state}', flush=True)
                print(f'[RESULT {inference_index}] prediction={pred} p_fall={probability:.4f} '
                      f'AI={ai_seconds}s stream_lag={event["stream_latency_seconds"]}s '
                      f'publish={should_publish}', flush=True)
                write_jsonl(args.metrics, {
                    'at': utc_now(), 'event_id': event['event_id'], 'prediction': pred,
                    'fall_probability': probability, 'published': should_publish,
                    'reason': publish_reason, 'ai_seconds': ai_seconds,
                    'stream_latency_seconds': event['stream_latency_seconds'],
                    'stream_quality': window_quality, 'rx_counters': rx_stats,
                    'window_file': filename,
                })
                if args.max_inferences and inference_index >= args.max_inferences:
                    print('[STOP] Reached max inference count', flush=True)
                    break
            finally:
                result_path.unlink(missing_ok=True)
                if not args.keep_windows:
                    # Only discard the derived copy. RAW history remains.
                    window_path.unlink(missing_ok=True)
    except KeyboardInterrupt:
        print('\n[STOP] Ctrl+C received', flush=True)
    finally:
        receiver.stop()
        print(f'[SUMMARY] RX1={receiver.counts[1]} RX2={receiver.counts[2]}; '
              f'raw_segments_closed={receiver.raw_closed}; '
              f'invalid_datagrams={receiver.invalid_datagrams}', flush=True)
    if receiver.receiver_error:
        raise RuntimeError(receiver.receiver_error)
    return 0


def main():
    p = build_parser()
    args = p.parse_args()
    validate_args(p, args)
    try:
        return run(args)
    except (OSError, ImportError, ValueError, RuntimeError) as exc:
        print(f'[ERROR] {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
