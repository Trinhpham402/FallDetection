import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
import unittest
sys.path.insert(0,str(Path(__file__).parent))
from notify_state_fcm_v16 import parse_new_fall

class ClassifyTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026,12,1,0,0,tzinfo=timezone.utc)
        self.item = {'prediction':1,'label':'fall','model_version':'v16','source':'replay',
                     'timestamp':self.now.isoformat(),'fall_probability':0.95,
                     'device_id':'ROOM-01','capture_file':'FA17.csv','event_id':'abc'}
    def test_replay_requires_opt_in(self):
        self.assertIsNone(parse_new_fall(self.item,allow_replay_demo=False,now=self.now))
        self.assertEqual(parse_new_fall(self.item,allow_replay_demo=True,now=self.now).capture_file,'FA17.csv')
    def test_not_fall(self):
        self.item['prediction']=0
        self.assertIsNone(parse_new_fall(self.item,allow_replay_demo=True,now=self.now))
    def test_stale(self):
        self.item['timestamp']=(self.now-timedelta(minutes=3)).isoformat()
        self.assertIsNone(parse_new_fall(self.item,allow_replay_demo=True,now=self.now))
    def test_wrong_model(self):
        self.item['model_version']='v13'
        self.assertIsNone(parse_new_fall(self.item,allow_replay_demo=True,now=self.now))
    def test_live(self):
        self.item['source']='live'
        self.assertIsNotNone(parse_new_fall(self.item,allow_replay_demo=False,now=self.now))
    def test_invalid_score(self):
        self.item['fall_probability']=3
        self.assertIsNone(parse_new_fall(self.item,allow_replay_demo=True,now=self.now))

if __name__=='__main__':unittest.main()
