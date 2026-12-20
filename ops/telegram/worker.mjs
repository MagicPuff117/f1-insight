// Cloudflare Worker. Только исходящие запросы VPS; публичного webhook нет.
export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname
    if (path === '/health' && request.method === 'GET') return new Response('ok')
    const {RELAY_SECRET: secret, TELEGRAM_TOKEN: token, OWNER_ID: owner} = env
    if (!secret || secret.length < 32 || !token || !/^[1-9]\d+$/.test(owner))
      return new Response(null, {status: 503})
    if (request.method !== 'POST' || !['/poll', '/send'].includes(path) ||
        request.headers.get('authorization') !== `Bearer ${secret}`)
      return new Response(null, {status: 403})
    try {
      const body = await request.json()
      if (body.chat_id !== owner) return new Response(null, {status: 403})
      const poll = path === '/poll'
      if (poll ? !Number.isSafeInteger(body.offset) || body.offset < 0 :
          typeof body.text !== 'string' || !body.text.length || body.text.length > 4000)
        return new Response(null, {status: 400})
      const payload = poll
        ? {offset: body.offset, timeout: 0, limit: 20, allowed_updates: ['message']}
        : {chat_id: owner, text: body.text, link_preview_options: {is_disabled: true}}
      const response = await fetch(`https://api.telegram.org/bot${token}/${poll ? 'getUpdates' : 'sendMessage'}`, {
        method: 'POST', redirect: 'error', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(payload), signal: AbortSignal.timeout(8000)
      })
      if (!response.ok) throw new Error()
      const result = await response.json()
      if (!result.ok) throw new Error()
      if (!poll) return Response.json({ok: true})
      const updates = result.result.map(({update_id: id, message: m}) => {
        const valid = m?.chat?.type === 'private' && String(m.chat.id) === owner &&
          String(m.from?.id) === owner && !m.from?.is_bot && !m.forward_origin &&
          typeof m.text === 'string' && Math.abs(Date.now()/1000 - m.date) < 300
        return {id, text: valid ? m.text.slice(0, 400) : null}
      })
      return Response.json({updates}, {headers: {'Cache-Control': 'no-store'}})
    } catch {
      return new Response(null, {status: 502})
    }
  }
}
