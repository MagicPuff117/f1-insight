import test from 'node:test'
import assert from 'node:assert/strict'
import worker from './worker.mjs'

const env = {OWNER_ID:'123', RELAY_SECRET:'x'.repeat(32), TELEGRAM_TOKEN:'mock'}
const request = (path, body, secret = env.RELAY_SECRET) => worker.fetch(new Request('https://demo.invalid/'+path, {
  method:'POST', headers:{authorization:`Bearer ${secret}`}, body:JSON.stringify({chat_id:'123', ...body})
}), env)

test('Reject unauthorized requests and arbitrary recipients', async t => {
  t.mock.method(globalThis, 'fetch', () => assert.fail('Unexpected network request'))
  assert.equal((await request('send', {text:'test'}, 'wrong')).status, 403)
  assert.equal((await request('send', {chat_id:'999', text:'test'})).status, 403)
  assert.equal((await request('poll', {offset:-1})).status, 400)
})

test('Only recent private messages from the owner reach the observer', async t => {
  const m = {chat:{type:'private', id:123}, from:{id:123}, date:Date.now()/1000, text:'/report'}
  const rows = [m, {...m, from:{id:321}}, {...m, date:0}, {...m, forward_origin:{}}, {...m, chat:{type:'group',id:123}}]
  t.mock.method(globalThis, 'fetch', async () => Response.json({
    ok:true, result:rows.map((message, update_id) => ({message,update_id}))
  }))
  const response = await request('poll', {offset:0})
  assert.deepEqual((await response.json()).updates.map(u=>u.text), ['/report',null,null,null,null])
})

test('Never relay Telegram errors or bot credentials', async t => {
  t.mock.method(globalThis, 'fetch', async () => new Response('private', {status:429}))
  const response = await request('send', {text:'test'})
  assert.equal(response.status, 502)
  assert.equal(await response.text(), '')
})
