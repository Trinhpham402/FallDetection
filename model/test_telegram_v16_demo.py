"""Offline tests: no Telegram network requests, no bot credentials."""
import json
from datetime import datetime, timezone, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.request import urlopen

from serve import handler
from serve_v16_telegram_demo import ReplayNotifier, valid_fresh_replay_fall, replay_key


def item(**updates):
    out = dict(prediction=1, label='fall', source='replay', model_version='v16',
        device_id='ROOM-01', node_id=1, capture_file='FA17.csv',
        timestamp=datetime.now(timezone.utc).isoformat(), event_id='first',
        fall_probability=.9858)
    out.update(updates)
    return out


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.calls = []
        self.t = [1.0]
        def fake_call(token, method, payload):
            self.calls.append((token, method, payload))
            return {'ok':True}
        self.notifier = ReplayNotifier('TEST_TOKEN', 'TEST_CHAT',
            Path(self.temp.name)/'sent.json', cooldown_seconds=60,
            call=fake_call, clock=lambda: self.t[0])

    def test_only_fresh_v16_replay_fall(self):
        for changes in [
            {'prediction':0}, {'prediction':True}, {'source':'live'},
            {'model_version':'v13'}, {'timestamp':'1990-01-01T00:00:00+00:00'},
            {'timestamp':'nope'}, {'capture_file':None},
        ]:
            v=item(**changes)
            self.assertFalse(valid_fresh_replay_fall(v) if changes.get('capture_file', 'FA17.csv') is not None else False)
            self.assertFalse(self.notifier.inspect(v).startswith('SENT:'))
        self.assertFalse(self.calls)

    def test_send_once_per_capture_even_new_id_and_restart(self):
        self.assertTrue(self.notifier.inspect(item()).startswith('SENT:'))
        self.assertEqual(len(self.calls),1)
        self.assertIn('DEMO/REPLAY',self.calls[0][2]['text'])
        self.assertIn('KHÔNG PHẢI',self.calls[0][2]['text'])
        self.assertIn('SKIP: da gui',self.notifier.inspect(item(event_id='another')))
        self.assertEqual(len(self.calls),1)
        replacement=ReplayNotifier('TEST_TOKEN','TEST_CHAT',Path(self.temp.name)/'sent.json',
            call=lambda *args: self.fail('must not send duplicate'))
        self.assertIn('SKIP: da gui',replacement.inspect(item(event_id='another')))

    def test_cooldown_different_capture(self):
        self.notifier.inspect(item())
        self.assertIn('cooldown',self.notifier.inspect(item(capture_file='FA24.csv')))
        self.t[0]+=61
        self.assertTrue(self.notifier.inspect(item(capture_file='FA24.csv')).startswith('SENT:'))
        self.assertEqual(len(self.calls),2)

    def test_server_remains_readonly_and_flutter_compatible(self):
        p=Path(self.temp.name)/'latest.json'
        p.write_text(json.dumps(item()),encoding='utf-8')
        server=ThreadingHTTPServer(('127.0.0.1',0),handler(p))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            base=f'http://127.0.0.1:{server.server_address[1]}'
            with urlopen(base+'/api/prediction/latest') as r:
                data=json.load(r)
                self.assertEqual(r.status,200)
                self.assertEqual(r.headers.get('Access-Control-Allow-Origin'),'*')
                self.assertEqual(data['prediction'],1)
            with urlopen(base+'/health') as r:
                self.assertEqual(json.load(r)['status'],'ok')
            self.assertEqual(self.calls, [])  # A GET never triggers Telegram.
        finally:
            server.shutdown();server.server_close();thread.join(timeout=2)

if __name__=='__main__':
    unittest.main()
