"""Run with: py -3 -m unittest discover -s backend -p 'test_*.py' -v"""
from http.server import ThreadingHTTPServer
from threading import Thread
from urllib.request import urlopen
import json
import unittest

from server import FallAlertGate, Handler, alert_message


class FakeClock:
    def __init__(self):
        self.now = 0

    def __call__(self):
        return self.now


class FakeSender:
    def __init__(self):
        self.events = []

    def enqueue(self, payload):
        self.events.append(payload)
        return True


class GateTests(unittest.TestCase):
    def test_transition_and_repeat(self):
        clock = FakeClock()
        gate = FallAlertGate(cooldown_seconds=60, clock=clock)
        self.assertTrue(gate.observe(1))
        self.assertFalse(gate.observe(1))
        gate.observe(0)
        clock.now = 10
        self.assertFalse(gate.observe(1))
        gate.observe(0)
        clock.now = 61
        self.assertTrue(gate.observe(1))

    def test_never_alert_for_normal(self):
        gate = FallAlertGate()
        self.assertFalse(gate.observe(0))

    def test_invalid_value(self):
        with self.assertRaises(ValueError):
            FallAlertGate().observe(2)

    def test_alert_message_is_explicitly_mock(self):
        message = alert_message({'timestamp': '2026-11-16T12:00:00+07:00'})
        self.assertIn('ROOM-01', message)
        self.assertIn('API MOCK', message)
        self.assertIn('KHÔNG PHẢI AI THẬT', message)


class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        cls.server.fall_alert_gate = FallAlertGate(cooldown_seconds=0)
        cls.server.telegram_dispatcher = FakeSender()
        cls.thread = Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.server.server_address[1]}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def get(self, value):
        with urlopen(self.base + '/prediction?value=' + str(value)) as resp:
            return json.load(resp)

    def test_api_unchanged_and_alert_gated(self):
        self.assertEqual(self.get(0)['source'], 'api_mock')
        self.assertEqual(self.get(1)['prediction'], 1)
        self.assertEqual(len(self.server.telegram_dispatcher.events), 1)
        self.get(1)
        self.assertEqual(len(self.server.telegram_dispatcher.events), 1)
        self.get(0)
        self.get(1)
        self.assertEqual(len(self.server.telegram_dispatcher.events), 2)


if __name__ == '__main__':
    unittest.main()
