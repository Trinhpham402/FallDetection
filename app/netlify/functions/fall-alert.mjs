import { getStore } from '@netlify/blobs';
import { processDemoFall } from '../lib/alert-core.mjs';

function cors(origin) {
  const canonical = process.env.ALERT_ALLOWED_ORIGIN || 'https://wifi-fall-monitor.netlify.app';
  const isDev = origin?.startsWith('http://localhost:') || origin?.startsWith('http://127.0.0.1:');
  const allow = origin === canonical || isDev;
  return allow ? {
    'Access-Control-Allow-Origin': origin,
    'Access-Control-Allow-Headers': 'Content-Type, X-Demo-Pin',
    'Access-Control-Allow-Methods': 'POST, OPTIONS',
    'Vary': 'Origin',
  } : {};
}

export default async function handler(request) {
  const origin = request.headers.get('origin');
  const headers = {...cors(origin), 'Cache-Control': 'no-store', 'Content-Type': 'application/json; charset=utf-8'};
  const json = (status, body) => new Response(JSON.stringify(body), {status, headers});

  if (origin && !('Access-Control-Allow-Origin' in headers)) {
    return json(403, {ok:false, error:'Origin không được phép.'});
  }
  if (request.method === 'OPTIONS') {
    return new Response(null, {status:204, headers});
  }
  if (request.method !== 'POST') {
    return json(405, {ok:false, error:'Chỉ hỗ trợ POST.'});
  }
  if (Number(request.headers.get('content-length') || '0') > 2048) {
    return json(413, {ok:false, error:'Yêu cầu quá lớn.'});
  }
  let body;
  try {
    body = await request.json();
  } catch (_) {
    return json(400, {ok:false, error:'JSON không hợp lệ.'});
  }

  const outcome = await processDemoFall({
    body,
    pin: request.headers.get('x-demo-pin'),
    config: {
      token: process.env.TELEGRAM_BOT_TOKEN,
      chatId: process.env.TELEGRAM_CHAT_ID,
      demoPin: process.env.ALERT_DEMO_PIN,
    },
    reserve: async (key) => {
      const store = getStore('wifi-fall-alert-demo');
      const {modified} = await store.set(key, new Date().toISOString(), {onlyIfNew: true});
      return modified;
    },
    send: async ({token, chatId, message}) => {
      const response = await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
        method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({chat_id:chatId, text:message}),
        signal:AbortSignal.timeout(8000),
      });
      if (!response.ok) throw new Error('Telegram returned non-200 status');
      const result = await response.json();
      if (!result.ok) throw new Error('Telegram did not confirm send');
    },
  });
  return json(outcome.status, outcome.body);
}
