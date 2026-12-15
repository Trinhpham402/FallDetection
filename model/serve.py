"""LAN-only, read-only demo API for integration smoke test. No auth, no public exposure."""
import argparse,json
from datetime import datetime,timezone
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit

def handler(path):
    class Handler(BaseHTTPRequestHandler):
        def reply(self,status,obj):
            b=json.dumps(obj,ensure_ascii=False).encode();self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.send_header('Access-Control-Allow-Origin','*');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
        def do_GET(self):
            u=urlsplit(self.path)
            if u.path in ('/health','/api/health'):return self.reply(200,{'status':'ok','mode':'integration_demo'})
            if u.path not in ('/prediction','/prediction/latest','/api/prediction/latest'):return self.reply(404,{'error':'not_found'})
            if u.query:return self.reply(400,{'error':'read_only; cannot force prediction'})
            try:
                result=json.loads(path.read_text(encoding='utf8'))
                age=(datetime.now(timezone.utc)-datetime.fromisoformat(result['timestamp'])).total_seconds()
                if result['source'] not in ('replay','live') or type(result['prediction']) is not int or result['prediction'] not in (0,1) or not -60<=age<=60:raise ValueError('invalid or stale')
                return self.reply(200,result)
            except (OSError,ValueError,KeyError,TypeError):return self.reply(503,{'error':'no_fresh_prediction'})
    return Handler

def main():
    p=argparse.ArgumentParser();p.add_argument('--bind',default='127.0.0.1');p.add_argument('--port',type=int,default=8000);p.add_argument('--state',default='state/latest.json');a=p.parse_args()
    s=ThreadingHTTPServer((a.bind,a.port),handler(Path(a.state)));print(f'Listening {a.bind}:{a.port} (read only)',flush=True);s.serve_forever()
if __name__=='__main__':main()
