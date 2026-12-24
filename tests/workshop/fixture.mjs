import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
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

export async function checkFailedWrites(cache, dir) {
  const { run } = await import(pathToFileURL(cache + '/session.mjs'))
  const { moduleStore } = await import(pathToFileURL(cache + '/modules.mjs'))
  const state = fs.readFileSync(dir + '/state.json')
  const page = dir + '/site/index.html'
  const html = fs.readFileSync(page)
  for (const target of ['modules/', 'session.lock', 'session.lock.resume-', 'preparing', 'expected/state.json.new',
    'new/state.json.new', 'original/state.json.new', 'new/site/snapshot.json.new', 'index.html']) {
    for (const mode of ['partial', 'edit', 'replace']) {
      const { openSync, writeFileSync } = fs
      const prior = new Set(fs.readdirSync(dir))
      if (target === 'index.html') fs.unlinkSync(page)
      let output, descriptor, expected
      fs.openSync = (file, flags, ...args) => {
        const fd = openSync(file, flags, ...args)
        if (flags === 'wx' && file.includes('/' + target)) {
          output = file
          descriptor = fd
        }
        return fd
      }
      fs.writeFileSync = (file, data, ...args) => {
        if (file !== descriptor) return writeFileSync(file, data, ...args)
        const prefix = Buffer.from(data).subarray(0, 2)
        writeFileSync(file, prefix, ...args)
        expected = mode === 'edit' ? Buffer.from('Independent edit') : prefix
        if (mode === 'replace') fs.unlinkSync(output)
        if (mode !== 'partial') writeFileSync(output, expected)
        throw Error('Interrupted output')
      }
      try {
        const failure = /Interrupted output|Review changed/
        if (target === 'modules/') assert.throws(() => moduleStore(dir).pack('experiments', [{ id: 'new-study' }]), failure)
        else if (target.startsWith('new/')) await assert.rejects(run('writeBrief', dir, { key: JSON.parse(state).key, action: 'poteto' }), failure)
        else await assert.rejects(run(target === 'session.lock' ? 'close' : 'open', dir), failure)
      } finally {
        Object.assign(fs, { openSync, writeFileSync })
        if (target === 'index.html') fs.writeFileSync(page, html)
      }
      assert.ok(expected, target)
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), state)
      const created = fs.readdirSync(dir).filter(name => !prior.has(name))
      const copies = created.filter(name => name.includes('.displaced-')).map(name => path.join(dir, name))
      const retained = [output, ...copies].filter(file => fs.existsSync(file) && fs.readFileSync(file).equals(expected))
      assert.equal(retained.length, mode === 'partial' ? 0 : 1, target + ' ' + mode)
      for (const file of new Set([...retained, ...copies])) fs.unlinkSync(file)
      for (const name of created) if (name.startsWith('resume-')) fs.rmSync(path.join(dir, name), { recursive: true })
    }
  }
}
