"""Run with: py -3 -m unittest discover -s backend -p 'test_*.py'"""
from http.server import ThreadingHTTPServer
import json
from threading import Thread
import unittest
from urllib.request import urlopen
from urllib.error import HTTPError
from server import Handler


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        cls.thread = Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.server.server_address[1]}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def get_json(self, suffix):
        with urlopen(self.base + suffix) as response:
            return json.loads(response.read().decode('utf-8'))

    def test_health(self):
        self.assertEqual(self.get_json('/health')['source'], 'api_mock')

    def test_random_prediction(self):
        result = self.get_json('/prediction')
        self.assertIn(result['prediction'], (0, 1))
        self.assertEqual(result['source'], 'api_mock')
        self.assertNotIn('confidence', result)

    def test_fixed_values(self):
        for value, label in [(0, 'normal'), (1, 'fall')]:
            result = self.get_json(f'/prediction?value={value}')
            self.assertEqual(result['prediction'], value)
            self.assertEqual(result['label'], label)
            self.assertIn('+', result['timestamp'])

    def test_invalid(self):
        with self.assertRaises(HTTPError) as err:
            urlopen(self.base + '/prediction?value=2')
        self.assertEqual(err.exception.code, 400)


if __name__ == '__main__':
    unittest.main()
