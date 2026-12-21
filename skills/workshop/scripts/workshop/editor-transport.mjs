import { Agent, request } from 'node:http'
import { buffer } from 'node:stream/consumers'
import { editorDisconnected, matchesEditor } from './host.mjs'

const stateId = process.env.WORKSHOP_STATE_ID
delete process.env.WORKSHOP_STATE_ID
const origin = 'http://127.0.0.1:' + process.env.LAVISH_AXI_PORT
const fetch = globalThis.fetch

function send(agent, url, options) {
  return new Promise((resolve, reject) => {
    const req = request(url, { agent, ...options }, res => {
      buffer(res).then(body => new Response(body, { status: res.statusCode })).then(resolve, reject)
    })
    req.on('error', reject)
    req.end(options.body)
  })
}

globalThis.fetch = async (url, options) => {
  if (options?.method !== 'POST') return fetch(url, options)
  const target = new URL(url)
  if (!['/shutdown', '/api/sessions'].includes(target.pathname)) return fetch(url, options)

  const agent = new Agent({ keepAlive: true, maxSockets: 1 })
  try {
    if (target.origin !== origin) throw Error('Unexpected editor origin')
    const response = await send(agent, origin + '/health', { signal: AbortSignal.timeout(2000) })
    if (!(await matchesEditor(response, stateId))) throw Error('Unexpected editor')
    agent.createConnection = (_, done) => done(Error('Editor disconnected'))
    const result = await send(agent, url, { ...options, signal: AbortSignal.timeout(15000) })
    if (!result.ok) throw Error('Editor request failed')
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
