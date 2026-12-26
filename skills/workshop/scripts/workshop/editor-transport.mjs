import { editorDisconnected } from './host.mjs'
import { editorRequest } from './editor-request.mjs'

const stateId = process.env.WORKSHOP_STATE_ID
delete process.env.WORKSHOP_STATE_ID
const origin = 'http://127.0.0.1:' + process.env.LAVISH_AXI_PORT
const fetch = globalThis.fetch

globalThis.fetch = async (url, options) => {
  if (options?.method !== 'POST') return fetch(url, options)
  const target = new URL(url)
  if (!['/shutdown', '/api/sessions'].includes(target.pathname)) return fetch(url, options)

  try {
    const result = await editorRequest(origin, stateId, url, options, 15000)
    if (!result.ok) throw Error('Editor request failed')
    return result
  } catch {
    // The editor ignores shutdown request failures and can still report success.
    process.exit(editorDisconnected)
  }
}

const kill = process.kill
process.kill = (pid, signal) => signal === 0 ? kill(pid, 0) : process.exit(editorDisconnected)
process.argv[1] = import.meta.dirname + '/editor/dist/cli.mjs'
await import('./editor/dist/cli.mjs')
