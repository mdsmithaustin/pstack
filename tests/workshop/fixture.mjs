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
    const modes = ['partial', 'edit', 'replace', 'truncate', 'uncertain']
    if (target === 'preparing') modes.push('occupied', 'replaced-directory')
    for (const mode of modes) {
      const { openSync, writeFileSync, writeSync } = fs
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
      fs.writeSync = (file, data, ...args) => {
        if (file !== descriptor) return writeSync(file, data, ...args)
        if (!expected) {
          if (mode === 'uncertain') {
            expected = data.subarray(0, 2)
            writeSync(file, expected)
            throw Error('Interrupted output')
          }
          if (mode === 'truncate' && data.length === 1) {
            expected = Buffer.alloc(0)
            const count = writeSync(file, data)
            fs.truncateSync(output, 0)
            return count
          }
          const length = Math.min(data.length - 1, mode === 'truncate' ? 4 : 2)
          const remaining = mode === 'truncate' ? Math.min(2, length - 1) : length
          expected = mode === 'edit' ? Buffer.from('Independent edit') : data.subarray(0, remaining)
          if (length) return writeSync(file, data.subarray(0, length))
        }
        if (mode === 'truncate') fs.truncateSync(output, expected.length)
        if (mode === 'replace') fs.unlinkSync(output)
        if (mode === 'edit' || mode === 'replace') writeFileSync(output, expected)
        const folder = path.dirname(output)
        if (mode === 'occupied') writeFileSync(path.join(folder, 'other'), 'Keep')
        if (mode === 'replaced-directory') {
          fs.renameSync(folder, folder + '.held')
          fs.mkdirSync(folder)
        }
        throw Error('Interrupted output')
      }
      try {
        const failure = /Interrupted output|Review changed/
        if (target === 'modules/') assert.throws(() => moduleStore(dir).pack('experiments', [{ id: 'new-study' }]), failure)
        else if (target.startsWith('new/')) await assert.rejects(run('writeBrief', dir, { key: JSON.parse(state).key, action: 'poteto' }), failure)
        else await assert.rejects(run(target === 'session.lock' ? 'close' : 'open', dir), failure)
      } finally {
        Object.assign(fs, { openSync, writeSync })
        if (target === 'index.html') fs.writeFileSync(page, html)
      }
      assert.ok(expected, target)
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), state)
      const created = fs.readdirSync(dir).filter(name => !prior.has(name))
      const copies = created.filter(name => name.includes('.displaced-')).map(name => path.join(dir, name))
      if (mode === 'partial' || mode === 'occupied' || mode === 'replaced-directory') {
        assert.equal(fs.lstatSync(output, { throwIfNoEntry: false }), undefined, target)
        assert.ok(!copies.some(file => file.includes(path.basename(output) + '.displaced-')), target)
        const folder = path.dirname(output)
        if (mode === 'occupied') assert.equal(fs.readFileSync(path.join(folder, 'other'), 'utf8'), 'Keep')
        if (mode === 'replaced-directory') {
          assert.deepEqual(fs.readdirSync(folder), [])
          assert.deepEqual(fs.readFileSync(path.join(folder + '.held', 'preparing')), expected)
        }
        if (mode === 'partial' && target === 'preparing') assert.equal(fs.existsSync(folder), false)
      }
      const retained = [output, ...copies].filter(file => fs.existsSync(file) && fs.readFileSync(file).equals(expected))
      if (mode === 'occupied' || mode === 'replaced-directory') assert.equal(retained.length, 0)
      else assert.equal(retained.length, mode === 'partial' ? 0 : 1, target + ' ' + mode)
      for (const file of new Set([...retained, ...copies])) fs.unlinkSync(file)
      for (const name of created) if (name.startsWith('resume-')) fs.rmSync(path.join(dir, name), { recursive: true })
    }
  }
}
