import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { editorRequest } from '../../skills/workshop/scripts/workshop/editor-request.mjs'

function stateId(dir) {
  const runtime = path.join(fs.realpathSync(path.dirname(dir)), path.basename(dir), 'state.json')
  return createHash('sha256').update(runtime).digest('hex').slice(0, 16)
}

export function stopFixture(cache, dir, port) {
  execFileSync(process.execPath, [cache + '/editor-transport.mjs', 'stop', '--port', port], {
    env: {
      ...process.env,
      LAVISH_AXI_STATE_DIR: dir,
      LAVISH_AXI_HOST: '127.0.0.1',
      LAVISH_AXI_PORT: port,
      LAVISH_AXI_TELEMETRY: '0',
      WORKSHOP_STATE_ID: stateId(dir),
    },
    stdio: 'pipe',
    timeout: 20000,
  })
}

export async function withReview(root, dir, url, close, test) {
  const id = stateId(dir + '/runtime')
  const origin = 'http://127.0.0.1:' + new URL(url).port
  let failure
  try {
    await test()
  } catch (error) {
    failure = error
  }
  try {
    close()
  } catch (error) {
    failure ??= error
    await editorRequest(origin, id, origin + '/shutdown', { method: 'POST' }, 3000).catch(() => {})
  }
  try {
    fs.rmSync(root, { recursive: true, force: true })
  } catch (error) {
    failure ??= error
  }
  if (failure) throw failure
}
