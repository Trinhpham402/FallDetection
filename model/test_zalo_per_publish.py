"""Offline checks only: NO Zalo messages are sent."""
import sys
import tempfile
from pathlib import Path
from datetime import datetime, timedelta, timezone
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from zalo_ai_v16_demo import Watcher, publication_key


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.sent = []
        def sender(token, method, payload):
            self.sent.append((method, payload["text"]))
            return {"ok": True}
        self.watcher = Watcher("dummy-token", "dummy-chat", Path(self.tmp.name) / "history.json", call=sender)
        self.now = datetime.now(timezone.utc)

    def pred(self, timestamp, *, prediction=1, source="replay", file="FA17.csv"):
        return {"prediction": prediction, "source": source, "model_version": "v16",
                "device_id": "ROOM-01", "node_id": 1, "event_id": "same-per-file",
                "timestamp": timestamp.isoformat(), "capture_file": file,
                "fall_probability": .95}

    def test_every_new_publish_of_same_csv_sends_once(self):
        a = self.pred(self.now)
        b = self.pred(self.now + timedelta(milliseconds=500))
        self.assertNotEqual(publication_key(a), publication_key(b))
        self.assertTrue(self.watcher.inspect(a, now=self.now).startswith("SENT"))
        self.assertIn("SKIP", self.watcher.inspect(a, now=self.now))
        self.assertTrue(self.watcher.inspect(b, now=self.now).startswith("SENT"))
        self.assertEqual(len(self.sent), 2)

    def test_nonfall_or_stale_does_not_send(self):
        self.assertIn("SKIP", self.watcher.inspect(self.pred(self.now, prediction=0), now=self.now))
        self.assertIn("SKIP", self.watcher.inspect(self.pred(self.now - timedelta(seconds=61)), now=self.now))
        self.assertEqual(len(self.sent), 0)

    def test_history_survives_restart(self):
        a = self.pred(self.now)
        self.watcher.inspect(a, now=self.now)
        def sender(token, method, payload):
            self.sent.append((method, payload["text"]))
            return {"ok": True}
        other = Watcher("dummy", "dummy", Path(self.tmp.name) / "history.json", call=sender)
        self.assertIn("SKIP", other.inspect(a, now=self.now))
        self.assertEqual(len(self.sent), 1)

if __name__ == "__main__":
    unittest.main(verbosity=2)
