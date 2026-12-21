import { Agent, request } from 'node:http'
import { once } from 'node:events'
import { editorDisconnected } from './host.mjs'

const stateId = process.env.WORKSHOP_STATE_ID
delete process.env.WORKSHOP_STATE_ID
const origin = 'http://127.0.0.1:' + process.env.LAVISH_AXI_PORT
const fetch = globalThis.fetch

async function send(agent, url, options) {
  const req = request(url, { agent, ...options })
  const received = once(req, 'response')
  req.end(options.body)
  const [res] = await received
  const chunks = []
  for await (const chunk of res) chunks.push(chunk)
  return new Response(Buffer.concat(chunks), { status: res.statusCode })
}

globalThis.fetch = async (url, options) => {
  if (options?.method !== 'POST') return fetch(url, options)
  const target = new URL(url)
  if (!['/shutdown', '/api/sessions'].includes(target.pathname)) return fetch(url, options)

  const agent = new Agent({ keepAlive: true, maxSockets: 1 })
  try {
    if (target.origin !== origin) throw Error('Unexpected editor origin')
    const response = await send(agent, origin + '/health', { signal: AbortSignal.timeout(2000) })
    if (!response.ok) throw Error('Editor not ready')
    const health = await response.json()
    if (!stateId || health.app !== 'lavish-axi' || health.state_id !== stateId) throw Error('Unexpected editor')
    agent.createConnection = (_, done) => done(Error('Editor disconnected'))
    const result = await send(agent, url, { ...options, signal: AbortSignal.timeout(15000) })
    if (!result.ok && target.pathname === '/shutdown') throw Error('Editor did not shut down')
    return result
  } catch {
    // The editor ignores shutdown request failures and can still report success.
    process.exit(editorDisconnected)
  } finally {
    agent.destroy()
  }
}

process.argv[1] = import.meta.dirname + '/editor/dist/cli.mjs'
await import('./editor/dist/cli.mjs')
