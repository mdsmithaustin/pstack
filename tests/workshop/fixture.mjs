import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'
import { editorRequest, freshHealth } from '../../skills/workshop/scripts/workshop/editor-request.mjs'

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

class CleanupFailure extends AggregateError {}

async function confirmStopped(origin) {
  for (let n = 0; n <= 60; n++) {
    try {
      await freshHealth(origin)
    } catch (error) {
      if (error.code === 'ECONNREFUSED') return
      if (error.code !== 'ECONNRESET') throw error
    }
    if (n < 60) await delay(50)
  }
  throw Error('Fixture editor still reachable')
}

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
  let closeError
  try {
    try {
      await close()
    } catch (error) {
      closeError = error
      const response = await editorRequest(origin, id, origin + '/shutdown', { method: 'POST' }, 3000)
      if (!response.ok) throw Error('Fixture shutdown failed with HTTP ' + response.status)
    }
    await confirmStopped(origin)
    if (!(failure instanceof CleanupFailure)) fs.rmSync(root, { recursive: true, force: true })
  } catch (error) {
    throw new CleanupFailure([failure, closeError, error].filter(Boolean), 'Workshop fixture cleanup failed')
  }
  if (failure || closeError) throw failure || closeError
}
