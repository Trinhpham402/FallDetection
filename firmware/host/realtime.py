#!/usr/bin/env python3
"""Receive continuous CSI in RAM, optionally calling a model adapter."""
import argparse
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import importlib.util
import json
import math
from pathlib import Path
import socket
import sys
import threading
import time

from collector import Packet, parse_datagram


@dataclass(frozen=True)
class Window:
    """Raw packets in RX time order; adapters own model-specific preprocessing."""

    packets: tuple[Packet, ...]
    generation: int


class LiveBuffer:
    def __init__(self, seconds=5.0, expected_rate=50.0, max_gap=0.2,
                 node_id=1, max_samples=10000):
        self.seconds = seconds
        self.expected_rate = expected_rate
        self.max_gap = max_gap
        self.node_id = node_id
        self.max_samples = max_samples
        self.packets = deque()
        self.generation = 0
        self.last_received = None
        self.stats = Counter()

    def reset(self, reason):
        self.packets.clear()
        self.last_received = None
        self.generation += 1
        self.stats['resets'] += 1
        self.stats[reason] += 1

    def expire(self, now):
        if self.last_received is not None and now - self.last_received > self.max_gap:
            self.reset('idle_gap')

    def feed(self, raw, now):
        self.expire(now)
        try:
            packet = parse_datagram(raw)
        except ValueError:
            self.stats['invalid'] += 1
            return False
        if packet.protocol == 'WTX1':
            self.stats['events'] += 1
            return False
        if packet.node_id != self.node_id:
            self.stats['other_node'] += 1
            return False
        # A legacy WCS1 length does not establish the PHY/subcarrier layout.
        if packet.protocol != 'WCS2':
            self.stats['unsupported_profile'] += 1
            return False
        if self.packets:
            previous = self.packets[-1]
            previous_key = (previous.tx_mac, previous.channel, previous.profile)
            key = (packet.tx_mac, packet.channel, packet.profile)
            if key != previous_key:
                self.reset('stream_changed')
            elif (packet.csi_seq, packet.rx_local_us) == (
                    previous.csi_seq, previous.rx_local_us):
                self.stats['duplicates'] += 1
                return False
            elif packet.rx_local_us <= previous.rx_local_us:
                # Reset conservatively on reboot or reordered UDP, never merge epochs.
                self.reset('timestamp_backwards')
            elif packet.rx_local_us - previous.rx_local_us > self.max_gap * 1e6:
                self.reset('rx_gap')
            else:
                delta = (packet.csi_seq - previous.csi_seq) & 0xffffffff
                if not 0 < delta < 0x80000000:
                    self.reset('sequence_backwards')
                else:
                    self.stats['sequence_missing'] += delta - 1
        self.packets.append(packet)
        self.last_received = now
        self.stats['csi'] += 1
        self.stats['first_word_invalid'] += bool(packet.flags & 1)
        cutoff = packet.rx_local_us - self.seconds * 1e6
        # Retain one packet at/before the left boundary for timestamp resampling.
        while len(self.packets) > 1 and self.packets[1].rx_local_us <= cutoff:
            self.packets.popleft()
        if len(self.packets) > self.max_samples:
            self.reset('capacity_exceeded')
            return False
        return True

    def status(self, now):
        self.expire(now)
        count = len(self.packets)
        span = ((self.packets[-1].rx_local_us - self.packets[0].rx_local_us) / 1e6
                if count > 1 else 0.0)
        ready = (span >= self.seconds
                 and count >= math.ceil(self.seconds * self.expected_rate * 0.9))
        return {'state': 'ready' if ready else ('warming_up' if count else 'waiting'),
                'samples': count, 'span_s': round(span, 3),
                'rate_hz': round((count - 1) / span, 2) if span else 0.0,
                'generation': self.generation, 'counts': dict(self.stats)}

    def snapshot(self, now):
        if self.status(now)['state'] != 'ready':
            return None
        return Window(tuple(self.packets), self.generation)


def load_predictor(adapter_path, weights):
    """Adapter must expose create_predictor(*, weights, device) -> callable."""
    path = Path(adapter_path).resolve()
    checkpoint = Path(weights).resolve()
    if not checkpoint.is_file():
        raise ValueError(f'Không tìm thấy checkpoint: {checkpoint}')
    spec = importlib.util.spec_from_file_location('fall_detection_adapter', path)
    if spec is None or spec.loader is None:
        raise ValueError(f'Không nạp được adapter Python: {path}')
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    predictor = module.create_predictor(weights=str(checkpoint), device='cpu')
    if not callable(predictor):
        raise ValueError('create_predictor() phải trả về callable nhận một Window')
    return predictor


def print_event(event):
    print(json.dumps(event, ensure_ascii=False, allow_nan=False), flush=True)


def serve(sock, buffer, predictor=None, interval=1.0, stop=None, emit=print_event):
    """Receive while a single worker predicts; never queue old windows."""
    stop = stop if stop is not None else threading.Event()
    sock.settimeout(0.05)
    future = None
    submitted_window = None
    last_end = None
    next_prediction = 0.0
    next_report = 0.0
    executor = ThreadPoolExecutor(max_workers=1)
    try:
        while not stop.is_set():
            now = time.monotonic()
            buffer.expire(now)
            if future is not None and future.done():
                result, elapsed = future.result()  # Model errors stop the service visibly.
                if (submitted_window.generation == buffer.generation
                        and buffer.last_received is not None):
                    emit({'type': 'prediction',
                          'rx_end_us': submitted_window.packets[-1].rx_local_us,
                          'generation': submitted_window.generation,
                          'compute_ms': round(elapsed * 1000, 2), 'result': result})
                else:
                    buffer.stats['stale_predictions'] += 1
                future = None
            if predictor is not None and future is None and now >= next_prediction:
                window = buffer.snapshot(now)
                if window is not None:
                    end = (window.generation, window.packets[-1].rx_local_us)
                    if end != last_end:
                        submitted_window = window
                        future = executor.submit(predict, predictor, window)
                        last_end = end
                        next_prediction = now + interval
            if now >= next_report:
                emit({'type': 'status', 'ai': 'loaded' if predictor else 'not_loaded',
                      **buffer.status(now)})
                next_report = now + 1.0
            try:
                raw, _ = sock.recvfrom(65535)
            except socket.timeout:
                continue
            buffer.feed(raw, time.monotonic())
    finally:
        executor.shutdown(wait=True, cancel_futures=True)
    return buffer.stats


def predict(predictor, window):
    started = time.monotonic()
    result = predictor(window)
    if not isinstance(result, dict):
        raise ValueError('Predictor phải trả về dict có thể xuất JSON')
    json.dumps(result, allow_nan=False)
    return result, time.monotonic() - started


def positive(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError('giá trị phải hữu hạn và lớn hơn 0')
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bind', default='0.0.0.0')
    parser.add_argument('--port', type=int, default=5005)
    parser.add_argument('--node-id', type=int, choices=(1, 2), default=1)
    parser.add_argument('--window-seconds', type=positive, default=5.0,
                        help='đổi theo cửa sổ train; mặc định 5s chỉ để thử receiver')
    parser.add_argument('--expected-rate', type=positive, default=50.0)
    parser.add_argument('--max-gap', type=positive, default=0.2)
    parser.add_argument('--interval', type=positive, default=1.0)
    parser.add_argument('--adapter', help='Python adapter của model mới')
    parser.add_argument('--weights', help='checkpoint; nạp một lần khi khởi động')
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('--port phải nằm trong 1..65535')
    if bool(args.adapter) != bool(args.weights):
        parser.error('--adapter và --weights phải đi cùng nhau')
    if math.ceil(args.window_seconds * args.expected_rate) + 2 > 10000:
        parser.error('cửa sổ quá lớn: tối đa 9998 mẫu kỳ vọng')
    try:
        predictor = load_predictor(args.adapter, args.weights) if args.adapter else None
        buffer = LiveBuffer(args.window_seconds, args.expected_rate,
                            args.max_gap, args.node_id)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind((args.bind, args.port))
            print_event({'type': 'listening', 'address': sock.getsockname(),
                         'ai': 'loaded' if predictor else 'not_loaded'})
            serve(sock, buffer, predictor, args.interval)
    except KeyboardInterrupt:
        return 130
    except Exception as error:
        print_event({'type': 'error', 'message': str(error)})
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
