import { Agent, request } from 'node:http'
import { buffer } from 'node:stream/consumers'
import { matchesEditor } from './host.mjs'

function send(agent, url, options) {
  return new Promise((resolve, reject) => {
    const req = request(url, { agent, ...options }, res => {
      buffer(res).then(body => new Response(body, { status: res.statusCode })).then(resolve, reject)
    })
    req.on('error', reject)
    req.end(options.body)
  })
}

export function freshHealth(origin) {
  return send(false, origin + '/health', { signal: AbortSignal.timeout(2000) })
}

export async function editorRequest(origin, stateId, url, options, timeout) {
  if (new URL(url).origin !== origin) throw Error('Unexpected editor origin')
  const agent = new Agent({ keepAlive: true, maxSockets: 1 })
  try {
    const response = await send(agent, origin + '/health', { signal: AbortSignal.timeout(2000) })
    if (!(await matchesEditor(response, stateId))) throw Error('Unexpected editor', { cause: response })
    agent.createConnection = (_, done) => done(Error('Editor disconnected'))
    return await send(agent, url, { ...options, signal: AbortSignal.timeout(timeout) })
  } finally {
    agent.destroy()
  }
}
