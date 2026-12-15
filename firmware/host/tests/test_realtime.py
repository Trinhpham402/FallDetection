from pathlib import Path
import queue
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collector
import realtime


def csi(seq, stamp, node=1, flags=0, mac='7ce8b1b272d0'):
    return collector.CSI_V2_HEADER.pack(
        b'WCS2', node, 6, -45, -95, flags, 1, 128, seq, stamp,
        bytes.fromhex(mac), 1, 0, 0, 0, 0, 0, stamp & 0xffffffff
    ) + struct.pack('128b', *range(-64, 64))


class MemorySocket:
    def __init__(self):
        self.incoming = queue.Queue()

    def settimeout(self, value):
        self.timeout = value

    def recvfrom(self, size):
        try:
            return self.incoming.get(timeout=self.timeout), ('test', 0)
        except queue.Empty:
            raise socket.timeout from None


class BufferTests(unittest.TestCase):
    def test_time_window_keeps_raw_flags_and_signed_bytes(self):
        buffer = realtime.LiveBuffer(seconds=0.1)
        for seq in range(20):
            buffer.feed(csi(seq, 1000000 + seq * 20000, flags=1), seq * 0.02)
        window = buffer.snapshot(0.38)
        self.assertIsNotNone(window)
        self.assertEqual(len(window.packets), 6)
        self.assertEqual(window.packets[0].csi_seq, 14)
        self.assertEqual(window.packets[0].flags, 1)
        self.assertEqual(struct.unpack('128b', window.packets[0].iq), tuple(range(-64, 64)))

    def test_does_not_treat_events_other_nodes_or_legacy_as_csi(self):
        buffer = realtime.LiveBuffer()
        event = collector.TX_EVENT.pack(
            b'WTX1', 1, 6, -45, 0, 1, 100, 200, bytes.fromhex('7ce8b1b272d0'))
        legacy = collector.CSI_HEADER.pack(
            b'WCS1', 1, 6, -45, -95, 0, 128, 1, 1000,
            bytes.fromhex('7ce8b1b272d0')) + bytes(128)
        for raw in (b'bad', event, csi(1, 1000, node=2), legacy):
            self.assertFalse(buffer.feed(raw, 0))
        self.assertEqual(len(buffer.packets), 0)
        for field in ('invalid', 'events', 'other_node', 'unsupported_profile'):
            self.assertEqual(buffer.stats[field], 1)

    def test_reboot_gap_stream_change_and_silence_reset_window(self):
        for raw, now, reason in (
                (csi(0, 100), 0.02, 'timestamp_backwards'),
                (csi(2, 1400000), 0.02, 'rx_gap'),
                (csi(2, 1020000, mac='001122334455'), 0.02, 'stream_changed'),
                (csi(2, 1020000), 0.3, 'idle_gap')):
            with self.subTest(reason=reason):
                buffer = realtime.LiveBuffer()
                buffer.feed(csi(1, 1000000), 0)
                old = buffer.generation
                buffer.feed(raw, now)
                self.assertGreater(buffer.generation, old)
                self.assertEqual(len(buffer.packets), 1)
                self.assertEqual(buffer.stats[reason], 1)
                self.assertIsNone(buffer.snapshot(now))
        buffer.expire(1)
        self.assertEqual(buffer.status(1)['state'], 'waiting')

    def test_duplicate_wrap_and_missing_sequence(self):
        buffer = realtime.LiveBuffer()
        buffer.feed(csi(0xffffffff, 1000000), 0)
        self.assertFalse(buffer.feed(csi(0xffffffff, 1000000), 0.01))
        buffer.feed(csi(0, 1020000), 0.02)
        buffer.feed(csi(3, 1080000), 0.08)
        self.assertEqual(buffer.generation, 0)
        self.assertEqual(buffer.stats['sequence_missing'], 2)
        self.assertEqual(buffer.stats['duplicates'], 1)

    def test_sparse_or_capacity_limited_window_cannot_predict(self):
        buffer = realtime.LiveBuffer(seconds=1, max_gap=0.3)
        for seq in range(6):
            buffer.feed(csi(seq, 1000000 + seq * 200000), seq * 0.2)
        self.assertIsNone(buffer.snapshot(1))
        small = realtime.LiveBuffer(max_samples=2)
        for seq in range(3):
            small.feed(csi(seq, 1000000 + seq * 20000), seq * 0.02)
        self.assertEqual(small.stats['capacity_exceeded'], 1)
        self.assertEqual(len(small.packets), 0)


class ServiceTests(unittest.TestCase):
    def test_service_emits_prediction_without_any_capture_files(self):
        stop = threading.Event()
        transport = MemorySocket()
        output = []

        for seq in range(8):
            transport.incoming.put(csi(seq, 1000000 + seq * 20000))

        def emit(event):
            output.append(event)
            if event['type'] == 'prediction':
                stop.set()

        timer = threading.Timer(2, stop.set)
        timer.start()
        try:
            realtime.serve(transport, realtime.LiveBuffer(seconds=0.1),
                           lambda window: {'test_samples': len(window.packets)},
                           stop=stop, emit=emit)
        finally:
            timer.cancel()
        predictions = [e for e in output if e['type'] == 'prediction']
        self.assertEqual(len(predictions), 1)
        self.assertGreaterEqual(predictions[0]['result']['test_samples'], 6)
        self.assertTrue(any(e.get('ai') == 'loaded' for e in output))

    def test_receiver_handles_reboot_while_model_is_busy_in_memory(self):
        transport = MemorySocket()
        buffer = realtime.LiveBuffer(seconds=0.1, max_gap=0.5)
        stop = threading.Event()
        predicting = threading.Event()
        release = threading.Event()
        failures = []
        output = []

        def predictor(window):
            predicting.set()
            if not release.wait(2):
                raise RuntimeError('model was not released')
            return {'test_only': True}

        def run():
            try:
                realtime.serve(transport, buffer, predictor, interval=1,
                               stop=stop, emit=output.append)
            except Exception as error:
                failures.append(error)

        for seq in range(8):
            transport.incoming.put(csi(seq, 1000000 + seq * 20000))
        worker = threading.Thread(target=run)
        worker.start()
        try:
            self.assertTrue(predicting.wait(2))
            transport.incoming.put(csi(0, 100))
            deadline = time.monotonic() + 2
            while buffer.stats['csi'] < 9 and time.monotonic() < deadline:
                time.sleep(0.005)
            self.assertEqual(buffer.stats['csi'], 9)
            self.assertEqual(buffer.stats['timestamp_backwards'], 1)
            release.set()
            deadline = time.monotonic() + 2
            while not buffer.stats['stale_predictions'] and time.monotonic() < deadline:
                time.sleep(0.005)
            self.assertEqual(buffer.stats['stale_predictions'], 1)
            self.assertFalse(any(e['type'] == 'prediction' for e in output))
        finally:
            stop.set()
            release.set()
            worker.join(timeout=3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(failures, [])

    def test_adapter_loads_once_and_receives_cpu_and_checkpoint_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            weights = path / 'test_checkpoint.pth'
            weights.write_bytes(b'test-only')
            adapter = path / 'adapter.py'
            adapter.write_text(
                'def create_predictor(*, weights, device):\n'
                '    return lambda window: {"weights": weights, "device": device}\n')
            predictor = realtime.load_predictor(adapter, weights)
            self.assertEqual(predictor(realtime.Window((), 0)),
                             {'weights': str(weights.resolve()), 'device': 'cpu'})

    def test_udp_continues_receiving_while_model_runs_and_drops_stale_result(self):
        stop = threading.Event()
        predicting = threading.Event()
        release = threading.Event()
        finished = threading.Event()
        events = []
        failures = []
        buffer = realtime.LiveBuffer(seconds=0.1, max_gap=0.3)

        def predictor(window):
            predicting.set()
            if not release.wait(3):
                raise RuntimeError('test did not release model')
            finished.set()
            return {'test_only': True}

        def run(receiver):
            try:
                realtime.serve(receiver, buffer, predictor, interval=1,
                               stop=stop, emit=events.append)
            except Exception as error:
                failures.append(error)

        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver, \
                socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            receiver.bind(('127.0.0.1', 0))
            worker = threading.Thread(target=run, args=(receiver,))
            worker.start()
            try:
                for seq in range(8):
                    sender.sendto(csi(seq, 1000000 + seq * 20000), receiver.getsockname())
                self.assertTrue(predicting.wait(2))
                # The receiver must process this reboot while inference is blocked.
                sender.sendto(csi(0, 100), receiver.getsockname())
                deadline = time.monotonic() + 2
                while buffer.generation == 0 and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertGreater(buffer.generation, 0)
                self.assertEqual(buffer.stats['csi'], 9)
                release.set()
                self.assertTrue(finished.wait(2))
                deadline = time.monotonic() + 2
                while not buffer.stats['stale_predictions'] and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertEqual(buffer.stats['stale_predictions'], 1)
                self.assertFalse(any(e['type'] == 'prediction' for e in events))
            finally:
                stop.set()
                release.set()
                worker.join(timeout=3)
            self.assertFalse(worker.is_alive())
        self.assertEqual(failures, [])

    def test_model_output_and_errors_are_not_hidden(self):
        window = realtime.Window((), 0)
        result, elapsed = realtime.predict(lambda _: {'p_fall': 0.2}, window)
        self.assertEqual(result, {'p_fall': 0.2})
        self.assertGreaterEqual(elapsed, 0)
        with self.assertRaises(ValueError):
            realtime.predict(lambda _: {'p_fall': float('nan')}, window)
        with self.assertRaises(ValueError):
            realtime.predict(lambda _: 'not a mapping', window)
        with self.assertRaisesRegex(RuntimeError, 'model failed'):
            def broken(_):
                raise RuntimeError('model failed')
            realtime.predict(broken, window)


if __name__ == '__main__':
    unittest.main()
