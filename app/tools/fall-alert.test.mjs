import test from 'node:test';
import assert from 'node:assert/strict';
import { processDemoFall } from '../netlify/lib/alert-core.mjs';

const at = Date.parse('2026-11-16T10:00:00.000Z');
const goodBody = {prediction:1, timestamp:new Date(at).toISOString(), source:'mock', device_id:'ROOM-01'};
const settings = {token:'fake-token', chatId:'fake-chat', demoPin:'abcdefghijklmnop'};
const run = (changes={}) => processDemoFall({body:goodBody, pin:settings.demoPin, config:settings, reserve: async()=>true, send:async()=>{}, now:()=>at, ...changes});

test('accepts a valid mock fall', async()=>{const r=await run();assert.equal(r.status,200);assert.equal(r.body.sent,true);});
test('rejects wrong PIN', async()=>{const r=await run({pin:'wrong'});assert.equal(r.status,401);});
test('rejects normal prediction', async()=>{const r=await run({body:{...goodBody,prediction:0}});assert.equal(r.status,400);});
test('rejects purported AI or API events', async()=>{const r=await run({body:{...goodBody,source:'ai'}});assert.equal(r.status,400);});
test('rejects old timestamps', async()=>{const r=await run({body:{...goodBody,timestamp:'2026-11-15T10:00:00Z'}});assert.equal(r.status,400);});
test('does not send repeated event in same time bucket', async()=>{let count=0;const r=await run({reserve:async()=>false,send:async()=>{count++}});assert.equal(r.body.sent,false);assert.equal(count,0);});
test('fails closed when storage unavailable', async()=>{let count=0;const r=await run({reserve:async()=>{throw Error('down')},send:async()=>{count++}});assert.equal(r.status,503);assert.equal(count,0);});
test('telegram send failure is reported safely',async()=>{const r=await run({send:async()=>{throw Error('TOKEN_SECRET')}});assert.equal(r.status,502);assert.ok(!JSON.stringify(r).includes('TOKEN_SECRET'));});
