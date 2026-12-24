import assert from 'node:assert/strict'
import { execFile, execFileSync, spawnSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import { setTimeout as delay } from 'node:timers/promises'
import path from 'node:path'
import { pathToFileURL } from 'node:url'

const scripts = path.resolve(import.meta.dirname, '../../skills/workshop/scripts')
const launcher = scripts + '/workshop.mjs'
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-missing-site-'))
const dir = path.resolve(temp, 'review')
const file = dir + '/site/index.html'
const env = { PATH: temp, HOME: temp, XDG_CACHE_HOME: process.env.XDG_CACHE_HOME || path.join(os.homedir(), '.cache') }

function preload(name, source) {
  const url = pathToFileURL(path.join(temp, name))
  fs.writeFileSync(url, source)
  return url.href
}

function request(url) {
  return fetch(url, { headers: { connection: 'close' }, signal: AbortSignal.timeout(3000) })
}
function workshop(cmd, ...args) {
  return JSON.parse(execFileSync(process.execPath, [launcher, cmd, dir, ...args]))
}

// Repeating close on de91fa59 reported only a failed command when Lavish took the saved port.
async function checkCollision(url, duringResume) {
  const { port, origin } = new URL(url)
  const { cache } = JSON.parse(execFileSync(process.execPath, [launcher, 'readiness']))
  const stock = process.argv[2] || cache + '/node_modules/lavish-axi/dist/cli.mjs'
  const env = {
    ...process.env,
    LAVISH_AXI_STATE_DIR: temp + '/stock',
    LAVISH_AXI_HOST: '127.0.0.1',
    LAVISH_AXI_LINK_HOST: '127.0.0.1',
    LAVISH_AXI_TELEMETRY: '0',
    LAVISH_AXI_PORT: port,
  }
  const lavish = (...args) => execFileSync(process.execPath, [stock, ...args], { env, timeout: 20000 })
  async function processId() {
    const response = await request(origin + '/health')
    return (await response.json()).process_id
  }
  const saved = fs.readFileSync(dir + '/state.json')
  const html = temp + '/stock.html'
  fs.writeFileSync(html, '<!doctype html><title>Stock</title><h1>Stock</h1>')
  if (duringResume) execFileSync(process.execPath, [cache + '/editor/dist/cli.mjs', 'stop', '--port', port], {
    env: { ...env, LAVISH_AXI_STATE_DIR: dir + '/runtime' }, timeout: 20000,
  })
  lavish(html, '--no-open', '--no-gate')
  try {
    const id = await processId()
    assert.ok(id)
    if (duringResume) {
      const result = await duringResume()
      assert.equal(result.error?.code, 1, result.stderr)
      assert.match(result.stderr, new RegExp('port ' + port + ' is in use.*retry', 'i'))
      assert.equal(await processId(), id)
      return
    }
    for (const cmd of ['close', 'open', 'reopen']) {
      const result = spawnSync(process.execPath, [launcher, cmd, dir], { encoding: 'utf8', timeout: 20000 })
      assert.equal(result.status, 1)
      assert.match(result.stderr, new RegExp(`port ${port} is in use`, 'i'))
      assert.match(result.stderr, /retry/i)
      assert.equal(await processId(), id)
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
      assert.equal(fs.existsSync(file), false)
    }
  } finally {
    lavish('stop', '--port', port)
  }
  const ended = spawnSync(process.execPath, [launcher, 'open', dir], { encoding: 'utf8', timeout: 20000 })
  assert.equal(ended.status, 1)
  assert.match(ended.stderr, /review ended.*reopen/i)
  assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
  assert.equal(fs.existsSync(file), false)
}

function assertPublishedSequence(sequence) {
  assert.equal(JSON.parse(fs.readFileSync(dir + '/site/snapshot.json')).sequence, sequence)
  const payload = fs.readFileSync(file, 'utf8').match(/<script[^>]* id="payload">([^<]+)<\/script>/)[1]
  assert.equal(JSON.parse(payload).sequence, sequence)
}

function resumeAfterPoll(cmd, args, replacement) {
  const lock = dir + '/session.lock'
  const listener = dir + '/listener.json'
  const saved = fs.readFileSync(dir + '/state.json')
  fs.unlinkSync(file)
  fs.writeFileSync(listener, JSON.stringify({ pid: process.pid, harness: 'grok' }))
  fs.writeFileSync(lock, String(process.pid))
  const poll = preload('poll.mjs', `
    import fs from 'node:fs'
    const read = fs.readFileSync
    fs.readFileSync = (name, ...args) => {
      const data = read(name, ...args)
      if (name === ${JSON.stringify(lock)}) {
        const listener = ${JSON.stringify(listener)}
        const replacement = ${JSON.stringify(replacement)}
        if (replacement) fs.writeFileSync(listener, JSON.stringify(replacement))
        else fs.unlinkSync(listener)
        fs.renameSync(name, name + '.released')
      }
      return data
    }
  `)
  try {
    const result = spawnSync(process.execPath, ['--import', poll, launcher, cmd, dir, ...args], {
      env,
      encoding: 'utf8', timeout: 20000,
    })
    assert.equal(fs.readFileSync(lock + '.released', 'utf8'), String(process.pid))
    assert.ok(fs.existsSync(file), result.stderr)
    if (result.status !== 0) {
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
      assert.deepEqual(workshop('status').listener, replacement ?? null)
      assertPublishedSequence(JSON.parse(saved).sequence)
    }
    return result
  } finally {
    if (fs.existsSync(lock + '.released')) fs.unlinkSync(lock + '.released')
    else fs.rmSync(lock, { force: true })
    if (workshop('status').listener?.pid === process.pid) fs.unlinkSync(listener)
  }
}

// de91fa59 could not resume after publication saved state.json but missed site/index.html.
const seed = JSON.parse(fs.readFileSync(scripts + '/workshop/example.json'))
seed.design.questions[0].recommendation = seed.design.questions[0].options[0]
seed.walkthrough = [{ title: 'Invitation', caption: 'Check delivery.', png: 'invitation.png' }]
fs.writeFileSync(temp + '/invitation.png', Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=', 'base64'))
fs.writeFileSync(temp + '/design.json', JSON.stringify(seed))
const first = workshop('open', temp + '/design.json')
try {
  for (const cmd of ['open', 'reopen']) {
    if (cmd === 'reopen') workshop('close')
    fs.unlinkSync(file)
    if (cmd === 'reopen') await checkCollision(first.url)
    const resumed = workshop(cmd)
    assert.equal(resumed.url, first.url)
    assert.equal(resumed.key, first.key)
    assert.match(fs.readFileSync(file, 'utf8'), /<title>PStack Workshop<\/title>/)
    assert.equal((await request(first.url)).status, 200)
  }
  const { origin, pathname } = new URL(first.url)
  const ended = await fetch(origin + '/api/' + pathname.split('/').at(-1) + '/end', {
    method: 'POST', headers: { origin, connection: 'close' }, signal: AbortSignal.timeout(3000),
  })
  assert.equal((await ended.json()).status, 'ended')
  const saved = fs.readFileSync(dir + '/state.json')
  const { sequence } = JSON.parse(saved)
  for (const missing of [false, true]) {
    if (missing) fs.unlinkSync(file)
    const result = spawnSync(process.execPath, [launcher, 'open', dir], { encoding: 'utf8', timeout: 20000 })
    assert.equal(result.status, 1, result.stderr)
    assert.match(result.stderr, /review ended.*reopen/i)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
    assertPublishedSequence(sequence)
  }
  const route = ['--harness', 'grok']
  const live = { pid: process.pid, harness: 'grok' }
  const listenerFile = dir + '/listener.json'
  const review = origin + '/api/' + pathname.split('/').at(-1) + '/listener'
  const lifecycle = () => fetch(review, {
    method: 'POST', headers: { origin, connection: 'close' }, signal: AbortSignal.timeout(3000),
  })
  fs.writeFileSync(listenerFile, JSON.stringify(live))
  try {
    assert.equal((await lifecycle()).status, 409)
    assert.deepEqual(workshop('status').listener, live)
    const refused = spawnSync(process.execPath, [launcher, 'open', dir, ...route], { encoding: 'utf8', timeout: 20000 })
    assert.equal(refused.status, 1, refused.stderr)
    assert.match(refused.stderr, /review ended.*reopen/i)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
    assert.equal((await lifecycle()).status, 409)
    const resumed = workshop('reopen', ...route)
    assert.equal(resumed.url, first.url)
    assert.deepEqual(resumed.listener, live)
    assert.equal((await lifecycle()).status, 200)
    const active = fs.readFileSync(dir + '/state.json')
    for (const cmd of ['open', 'reopen']) {
      assert.deepEqual(workshop(cmd, ...route).listener, live)
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), active)
    }
  } finally {
    fs.unlinkSync(listenerFile)
  }
  assert.equal(workshop('reopen').url, first.url)
  const manual = resumeAfterPoll('open', [])
  assert.equal(manual.status, 0, manual.stderr)
  assert.equal(JSON.parse(manual.stdout).listener, null)
  const unavailable = resumeAfterPoll('reopen', route)
  assert.equal(unavailable.status, 1)
  assert.match(unavailable.stderr, /needs grok on PATH/)
  const conflict = resumeAfterPoll('open', route, { pid: process.pid, harness: 'codex' })
  assert.equal(conflict.status, 1)
  assert.match(conflict.stderr, /before switching routes/)
  const calls = temp + '/calls'
  const main = path.join(temp, 'grok.cjs')
  fs.writeFileSync(main, `
    const fs = require('node:fs')
    const state = JSON.parse(fs.readFileSync(${JSON.stringify(dir + '/state.json')}))
    fs.appendFileSync(${JSON.stringify(calls)}, state.sequence + '\\n')
    console.log('{"scenes":[]}')
  `)
  fs.copyFileSync(process.execPath, path.join(temp, process.platform === 'win32' ? 'grok.exe' : 'grok'))
  const harness = preload('harness.mjs', `
    import children from 'node:child_process'
    import { syncBuiltinESMExports } from 'node:module'
    if (process.send) {
      const spawn = children.ChildProcess.prototype.spawn
      children.ChildProcess.prototype.spawn = function (options) {
        if (options.file === 'grok') options.args.splice(1, 0, ${JSON.stringify(main)})
        return spawn.call(this, options)
      }
    } else {
      const fork = children.fork
      children.fork = (module, args, options) => fork(module, args, {
        ...options, execArgv: [...options.execArgv, '--import', import.meta.url],
      })
      syncBuiltinESMExports()
    }
  `)
  env.NODE_OPTIONS = '--import=' + harness
  fs.mkdirSync(dir + '/pause')
  try {
    const failed = resumeAfterPoll('open', route)
    assert.equal(failed.status, 1)
    assert.match(failed.stderr, /pause/)
  } finally {
    fs.rmdirSync(dir + '/pause')
  }
  const before = fs.readFileSync(dir + '/state.json')
  const reviewState = JSON.parse(before)
  function publicationFailure(cmd, expected, options = [], args = route) {
    const result = spawnSync(process.execPath, [...options, launcher, cmd, dir, ...args], {
      env, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(result.status, 1, result.stderr)
    assert.match(result.stderr, expected)
    assert.equal(workshop('status').listener, null)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), before)
    assertPublishedSequence(reviewState.sequence)
  }
  const image = dir + '/references/' + reviewState.walkthrough[0].sha256 + '.png'
  fs.renameSync(image, image + '.saved')
  try {
    publicationFailure('open', /ENOENT.*\.png/)
  } finally {
    fs.renameSync(image + '.saved', image)
  }
  const current = dir + '/current.json'
  fs.renameSync(current, current + '.saved')
  fs.mkdirSync(current)
  try {
    publicationFailure('reopen', /current\.json/)
  } finally {
    fs.rmdirSync(current)
    fs.renameSync(current + '.saved', current)
  }
  const beforeStateChange = `
    import path from 'node:path'
    const stat = fs.statSync
    fs.statSync = (name, options) => {
      if (typeof name === 'string' && name.endsWith(path.join('old', 'state.json')) &&
          fs.lstatSync(path.join(path.dirname(name), '..', 'current')).isFile()) beforeWrite()
      return stat(name, options)
    }
    const rename = fs.renameSync
    fs.renameSync = (from, to) => {
      if (to === ${JSON.stringify(dir + '/state.json')}) beforeWrite()
      rename(from, to)
      if (typeof afterLinks === 'function' && to === ${JSON.stringify(file)} && fs.lstatSync(to).isSymbolicLink()) afterLinks()
    }
  `
  const interrupted = preload('interrupted.mjs', `
    import fs from 'node:fs'
    ${beforeStateChange}
    function beforeWrite() {
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 500)
      throw Error('Review write interrupted')
    }
  `)
  publicationFailure('open', /Review write interrupted/, ['--import', interrupted])
  const illustrated = [...route, '--illustrate']
  publicationFailure('reopen', /Review write interrupted/, ['--import', interrupted], illustrated)
  assert.equal(fs.existsSync(calls), false)
  const departure = preload('departure.mjs', `
    import fs from 'node:fs'
    const json = Response.prototype.json
    Response.prototype.json = async function () {
      const body = await json.call(this)
      const listener = ${JSON.stringify(listenerFile)}
      if (typeof body?.active === 'boolean' && JSON.parse(fs.readFileSync(listener)).pid === ${process.pid}) {
        fs.unlinkSync(listener)
        fs.writeFileSync(${JSON.stringify(temp + '/observed')}, String(body.active))
      }
      return body
    }
  `)
  for (const cmd of ['open', 'reopen']) {
    fs.writeFileSync(listenerFile, JSON.stringify({ ...live, illustrate: true }))
    if (cmd === 'reopen') fs.utimesSync(listenerFile, 1, 1)
    publicationFailure(cmd, /Review write interrupted/, ['--import', departure, '--import', interrupted], illustrated)
    assert.equal(fs.readFileSync(temp + '/observed', 'utf8'), String(cmd === 'open'))
    assert.equal(fs.existsSync(calls), false)
  }
  const routed = resumeAfterPoll('reopen', route)
  assert.equal(routed.status, 0, routed.stderr)
  const { listener } = JSON.parse(routed.stdout)
  const recovered = JSON.parse(fs.readFileSync(dir + '/state.json'))
  assert.ok(recovered.sequence > reviewState.sequence)
  assertPublishedSequence(recovered.sequence)
  assert.equal(listener.harness, 'grok')
  assert.notEqual(listener.pid, process.pid)
  assert.deepEqual(workshop('status').listener, listener)
  assert.equal(workshop('pause').listener, null)
  assert.equal(fs.existsSync(calls), false)
  const exited = temp + '/exited'
  const silent = temp + '/silent'
  const childFixture = preload('child.mjs', `
    import fs from 'node:fs'
    import path from 'node:path'
    if (process.env.OUTCOME === 'fresh') process.exit(1)
    if (process.env.OUTCOME === 'write-failure') {
      const rename = fs.renameSync
      fs.renameSync = (from, to) => {
        if (path.basename(from) === 'publish') throw Error('Write interrupted')
        rename(from, to)
      }
    } else if (['exit', 'late-exit'].includes(process.env.OUTCOME)) {
      setInterval(() => {
        if (fs.existsSync(${JSON.stringify(temp + '/waiting')})) process.exit(1)
      }, 10)
      process.on('exit', () => fs.writeFileSync(${JSON.stringify(exited)}, ''))
    } else {
      const send = process.send.bind(process)
      process.send = message => {
        process.send = () => {
          fs.writeFileSync(${JSON.stringify(silent)}, '')
          return true
        }
        return send(message)
      }
    }
  `)
  const waiting = temp + '/waiting'
  const release = temp + '/release'
  const observed = temp + '/stale-owner'
  const barrier = preload('barrier.mjs', `
    import fs from 'node:fs'
    import http from 'node:http'
    import children from 'node:child_process'
    import { syncBuiltinESMExports } from 'node:module'
    if (['fresh', 'exit', 'silent', 'late-exit', 'write-failure'].includes(process.env.OUTCOME)) {
      const fork = children.fork
      children.fork = (module, args, options) => fork(module, args, {
        ...options, execArgv: ['--import', ${JSON.stringify(childFixture)}],
        env: { ...options.env, OUTCOME: process.env.OUTCOME },
      })
      syncBuiltinESMExports()
    }
    const outcome = process.env.OUTCOME
    if (outcome === 'contender') {
      const probe = process.kill
      process.kill = (pid, signal) => {
        try {
          return probe(pid, signal)
        } catch (error) {
          if (error.code === 'ESRCH' && pid === Number(process.env.PRIOR_PID)) {
            fs.writeFileSync(${JSON.stringify(observed)}, '')
            const deadline = Date.now() + 10000
            while (!fs.existsSync(${JSON.stringify(waiting)})) {
              if (Date.now() >= deadline) throw Error('Recovery did not start')
              Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 10)
            }
          }
          throw error
        }
      }
    }
    if (outcome === 'early') {
      const exec = children.execFileSync
      children.execFileSync = (...args) => {
        hold()
        return exec(...args)
      }
      syncBuiltinESMExports()
    }
    if (outcome === 'status') {
      const read = fs.readFileSync
      fs.readFileSync = (name, ...args) => {
        if (name === ${JSON.stringify(dir + '/state.json')}) {
          fs.writeFileSync(${JSON.stringify(release)}, '')
          const deadline = Date.now() + 5000
          while (JSON.parse(read(name)).ended) {
            if (Date.now() >= deadline) throw Error('Review did not reopen')
            Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 10)
          }
        }
        return read(name, ...args)
      }
    }
    function hold() {
      fs.writeFileSync(${JSON.stringify(waiting)}, '')
      const deadline = Date.now() + 15000
      while (!fs.existsSync(${JSON.stringify(release)})) {
        if (Date.now() >= deadline) throw Error('Publication timed out')
        Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 10)
      }
    }
    ${beforeStateChange}
    const link = fs.linkSync
    fs.linkSync = (from, to) => {
      if (to === ${JSON.stringify(listenerFile)} && outcome === 'conflict') hold()
      link(from, to)
      if (to === ${JSON.stringify(listenerFile)} && outcome === 'exit') hold()
      if (late && path.basename(to) === 'publish') {
        const request = http.request
        http.request = (...args) => {
          http.request = request
          syncBuiltinESMExports()
          afterLinks()
          return request(...args)
        }
        syncBuiltinESMExports()
      }
    }
    const late = ['late-exit', 'write-failure', 'pause', 'ended', 'occupied', 'interrupted-resume', 'recover'].includes(outcome)
    function beforeWrite() {
      if (late) return
      hold()
      if (outcome === 'interrupt') throw Error('Review write interrupted')
    }
    function afterLinks() {
      if (!late) return
      if (outcome === 'interrupted-resume') process.exit(17)
      hold()
    }
  `)
  const fresh = temp + '/fresh'
  try {
    const failed = spawnSync(process.execPath, ['--import', barrier, launcher, 'open', fresh, temp + '/design.json', ...route], {
      env: { ...env, OUTCOME: 'fresh' }, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(failed.status, 1, failed.stderr)
    assert.equal(failed.stderr.trim(), 'Workshop: Workshop listener failed to start')
  } finally {
    if (fs.existsSync(fresh + '/state.json')) execFileSync(process.execPath, [launcher, 'close', fresh])
  }
  async function checkServed(sequence) {
    const key = pathname.split('/').at(-1)
    const artifact = origin + '/artifact/' + key
    const response = await request(artifact + '/snapshot.json')
    assert.equal(response.status, 200)
    assert.equal((await response.json()).sequence, sequence)
    const begin = async (type, body) => {
      const result = await fetch(origin + '/api/' + key + '/' + type + '-loads/begin', {
        method: 'POST', headers: { origin, connection: 'close', 'content-type': 'application/json' },
        body: JSON.stringify(body), signal: AbortSignal.timeout(3000),
      })
      assert.equal(result.status, 200)
      return result.json()
    }
    const { chrome_load_token } = await begin('chrome', {})
    const load = await begin('artifact', { chrome_load_token })
    const page = await request(artifact + '/index.html?' + new URLSearchParams(load))
    assert.equal(page.status, 200)
    const payload = (await page.text()).match(/<script[^>]* id="payload">([^<]+)<\/script>/)[1]
    assert.equal(JSON.parse(payload).sequence, sequence)
  }
  const preparation = preload('preparation.mjs', `
    import fs from 'node:fs'
    import path from 'node:path'
    const write = fs.writeFileSync
    fs.writeFileSync = (file, ...args) => {
      write(file, ...args)
      if (typeof file === 'string' && file.endsWith(path.join('new', 'state.json')) &&
          process.env.STEP === 'state') process.exit(17)
    }
    const link = fs.linkSync
    fs.linkSync = (from, to) => {
      link(from, to)
      if (path.basename(to) === ({ old: 'current', new: 'publish' })[process.env.STEP]) process.exit(17)
    }
    const rename = fs.renameSync
    fs.renameSync = (from, to) => {
      rename(from, to)
      if (path.basename(from) === 'site' && path.basename(to) === process.env.STEP) process.exit(17)
    }
  `)
  const folders = [dir, dir + '/site']
  for (const folder of folders) {
    fs.mkdirSync(folder + '/resume-unused')
    fs.writeFileSync(folder + '/resume-unused/preparing', 'unrelated')
    fs.writeFileSync(folder + '/resume-unused/current', 'old')
    fs.writeFileSync(folder + '/resume-unused/transaction', fs.realpathSync(folder + '/resume-unused'))
  }
  for (const step of ['state', 'old', 'new']) {
    const before = fs.readFileSync(dir + '/state.json')
    const interrupted = spawnSync(process.execPath, ['--import', preparation, launcher, 'open', dir], {
      env: { ...env, STEP: step }, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(interrupted.status, 17, interrupted.stderr)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), before)
    assertPublishedSequence(JSON.parse(before).sequence)
    const resumed = workshop('open')
    assert.equal(resumed.url, first.url)
    assert.equal(resumed.key, first.key)
    const committed = JSON.parse(fs.readFileSync(dir + '/state.json'))
    assert.ok(committed.sequence > JSON.parse(before).sequence)
    assertPublishedSequence(committed.sequence)
    for (const folder of folders) {
      assert.deepEqual(fs.readdirSync(folder).filter(name => name.startsWith('resume-')), ['resume-unused'])
      assert.equal(fs.readFileSync(folder + '/resume-unused/preparing', 'utf8'), 'unrelated')
    }
  }
  fs.rmSync(dir + '/pause', { force: true })
  fs.writeFileSync(listenerFile, JSON.stringify(live))
  try {
    for (const cmd of ['open', 'reopen']) {
      fs.utimesSync(listenerFile, new Date(), new Date())
      const before = fs.readFileSync(dir + '/state.json')
      fs.unlinkSync(file)
      const interrupted = spawnSync(process.execPath, ['--import', preparation, launcher, cmd, dir, ...route], {
        env: { ...env, STEP: cmd === 'open' ? 'state' : 'new' }, encoding: 'utf8', timeout: 20000,
      })
      assert.equal(interrupted.status, 17, interrupted.stderr)
      assert.ok(fs.lstatSync(file).isFile())
      assert.deepEqual(workshop('status').listener, live)
      assert.ok(fs.readdirSync(dir).some(name => name.startsWith('resume-') && name !== 'resume-unused'))
      assert.deepEqual(workshop(cmd, ...route).listener, live)
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), before)
      assertPublishedSequence(JSON.parse(before).sequence)
      for (const folder of folders)
        assert.deepEqual(fs.readdirSync(folder).filter(name => name.startsWith('resume-')), ['resume-unused'])
    }
  } finally {
    fs.unlinkSync(listenerFile)
  }
  for (const folder of folders) fs.rmSync(folder + '/resume-unused', { recursive: true })
  const denied = preload('denied.mjs', `
    import fs from 'node:fs'
    import path from 'node:path'
    if (process.send) {
      const exists = fs.existsSync
      fs.existsSync = name => {
        const found = exists(name)
        if (found && name === ${JSON.stringify(file)}) {
          fs.existsSync = exists
          fs.unlinkSync(name)
        }
        return found
      }
    }
    const symlink = fs.symlinkSync
    fs.symlinkSync = (target, dest, type) => {
      if (process.env.FILE_ONLY && type === 'dir') return symlink(target, dest, type)
      throw Object.assign(Error('Link creation denied'), { code: 'EPERM', syscall: 'symlink' })
    }
    if (process.env.REFUSE_COMMIT || process.env.INTERRUPT_AFTER || process.env.BLOCK_SNAPSHOT) {
      const rename = fs.renameSync
      fs.renameSync = (from, to) => {
        if (process.env.REFUSE_COMMIT && path.basename(from) === 'publish') throw Error('Commit refused')
        if (process.env.BLOCK_SNAPSHOT && path.basename(from) === 'snapshot.json') throw Error('Snapshot is busy')
        rename(from, to)
        if (path.basename(to) === process.env.INTERRUPT_AFTER &&
            (path.basename(from) === 'publish' || path.basename(from) === 'snapshot.json')) process.exit(17)
      }
    }
  `)
  for (const cmd of ['open', 'reopen']) {
    if (cmd === 'reopen') {
      workshop('close')
      fs.unlinkSync(file)
    }
    const before = fs.readFileSync(dir + '/state.json')
    const args = ['--import', denied, launcher, cmd, dir]
    const failure = spawnSync(process.execPath, args, {
      env: { ...process.env, REFUSE_COMMIT: '1' }, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(failure.status, 1, failure.stderr)
    assert.match(failure.stderr, /could not publish.*retry/i)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), before)
    assertPublishedSequence(JSON.parse(before).sequence)
    if (cmd === 'reopen') fs.unlinkSync(file)
    const resumed = JSON.parse(execFileSync(process.execPath, args, {
      env: { ...process.env, FILE_ONLY: cmd === 'open' ? '1' : '' }, timeout: 20000,
    }))
    assert.equal(resumed.url, first.url)
    assert.equal(resumed.key, first.key)
    assert.equal(resumed.ended, false)
    const committed = JSON.parse(fs.readFileSync(dir + '/state.json'))
    assert.ok(committed.sequence > JSON.parse(before).sequence)
    assertPublishedSequence(committed.sequence)
    await checkServed(committed.sequence)
    assert.ok(!fs.readdirSync(dir).some(name => name.startsWith('resume-')))
  }
  const activeSequence = JSON.parse(fs.readFileSync(dir + '/state.json')).sequence
  const opened = JSON.parse(execFileSync(process.execPath, ['--import', denied, launcher, 'open', dir], { timeout: 20000 }))
  assert.equal(opened.url, first.url)
  assert.equal(opened.key, first.key)
  const openedSequence = JSON.parse(fs.readFileSync(dir + '/state.json')).sequence
  assert.ok(openedSequence > activeSequence)
  assertPublishedSequence(openedSequence)
  await checkServed(openedSequence)
  const blocked = cmd => spawnSync(process.execPath, ['--import', denied, launcher, cmd, dir], {
    env: { ...process.env, BLOCK_SNAPSHOT: '1' }, encoding: 'utf8', timeout: 20000,
  })
  const unfinished = blocked('open')
  assert.equal(unfinished.status, 1, unfinished.stderr)
  assert.match(unfinished.stderr, /saved.*finish publishing/i)
  const committedBytes = fs.readFileSync(dir + '/state.json')
  const committedSequence = JSON.parse(committedBytes).sequence
  assert.ok(committedSequence > openedSequence)
  assertPublishedSequence(openedSequence)
  await checkCollision(first.url, () => {
    for (const cmd of ['open', 'reopen', 'close']) {
      const refused = blocked(cmd)
      assert.equal(refused.status, 1, refused.stderr)
      assert.match(refused.stderr, new RegExp('port ' + new URL(first.url).port + ' is in use.*retry', 'i'))
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), committedBytes)
      assertPublishedSequence(openedSequence)
    }
    return new Promise(resolve => execFile(process.execPath, [launcher, 'open', dir], { timeout: 20000 },
      (error, stdout, stderr) => resolve({ error, stderr })))
  })
  assertPublishedSequence(openedSequence)
  for (const cmd of ['open', 'reopen', 'close']) {
    const retry = blocked(cmd)
    assert.equal(retry.status, 1, retry.stderr)
    assert.match(retry.stderr, /retry.*snapshot is busy/i)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), committedBytes)
    assertPublishedSequence(openedSequence)
  }
  const recoveredReview = workshop('open')
  assert.equal(recoveredReview.url, first.url)
  assert.equal(recoveredReview.key, first.key)
  const recoveredSequence = JSON.parse(fs.readFileSync(dir + '/state.json')).sequence
  assert.ok(recoveredSequence > committedSequence)
  assertPublishedSequence(recoveredSequence)
  await checkServed(recoveredSequence)
  for (const name of ['state.json', 'snapshot.json']) {
    const before = JSON.parse(fs.readFileSync(dir + '/state.json'))
    fs.writeFileSync(listenerFile, JSON.stringify(live))
    try {
      fs.unlinkSync(file)
      const interrupted = spawnSync(process.execPath, ['--import', denied, launcher, 'open', dir, ...route], {
        env: { ...env, INTERRUPT_AFTER: name }, encoding: 'utf8', timeout: 20000,
      })
      assert.equal(interrupted.status, 17, interrupted.stderr)
      const saved = fs.readFileSync(dir + '/state.json')
      const committed = JSON.parse(saved)
      assert.ok(committed.sequence > before.sequence)
      assert.deepEqual(workshop('status').listener, live)
      const resumed = workshop('reopen', ...route)
      assert.equal(resumed.url, first.url)
      assert.equal(resumed.key, first.key)
      assert.deepEqual(resumed.listener, live)
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
      assertPublishedSequence(committed.sequence)
      await checkServed(committed.sequence)
      assert.ok(!fs.readdirSync(dir).some(entry => entry.startsWith('resume-')))
    } finally {
      fs.unlinkSync(listenerFile)
    }
  }
  const blockedListener = preload('blocked-listener.mjs', `
    import children from 'node:child_process'
    import { syncBuiltinESMExports } from 'node:module'
    const fork = children.fork
    children.fork = (module, args, options) => fork(module, args, {
      ...options, execArgv: ['--import', ${JSON.stringify(denied)}],
      env: { ...options.env, BLOCK_SNAPSHOT: '1' },
    })
    syncBuiltinESMExports()
  `)
  const replacement = JSON.parse(execFileSync(process.execPath, ['--import', denied, '--import', blockedListener, launcher, 'open', dir, ...route], {
    env, timeout: 20000,
  }))
  assert.equal(replacement.listener.harness, 'grok')
  assert.deepEqual(workshop('status').listener, replacement.listener)
  const priorSequence = JSON.parse(fs.readFileSync(dir + '/state.json')).sequence
  for (let n = 0; n < 60 && fs.existsSync(file); n++) await delay(50)
  assert.equal(fs.existsSync(file), false)
  const failedResume = blocked('open')
  assert.equal(failedResume.status, 1, failedResume.stderr)
  assert.match(failedResume.stderr, /saved.*finish publishing/i)
  const savedReview = fs.readFileSync(dir + '/state.json')
  const savedSequence = JSON.parse(savedReview).sequence
  assert.ok(savedSequence > priorSequence)
  for (const cmd of ['open', 'reopen']) {
    const stamp = fs.statSync(listenerFile).mtimeMs
    const retry = blocked(cmd)
    assert.equal(retry.status, 1, retry.stderr)
    assert.match(retry.stderr, /retry.*snapshot is busy/i)
    for (let n = 0; n < 60 && fs.statSync(listenerFile).mtimeMs === stamp; n++) await delay(50)
    assert.ok(fs.statSync(listenerFile).mtimeMs > stamp)
    assert.deepEqual(workshop('status').listener, replacement.listener)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), savedReview)
    assertPublishedSequence(priorSequence)
  }
  const finished = workshop('open')
  assert.deepEqual(finished.listener, replacement.listener)
  assert.equal(finished.url, first.url)
  assert.equal(finished.key, first.key)
  assert.deepEqual(fs.readFileSync(dir + '/state.json'), savedReview)
  assertPublishedSequence(savedSequence)
  await checkServed(savedSequence)
  assert.equal(workshop('pause').listener, null)
  const cleanup = preload('cleanup.mjs', `
    import fs from 'node:fs'
    import path from 'node:path'
    const remove = fs.rmSync
    fs.rmSync = (folder, options) => {
      if (process.env.DESTINATION && options?.recursive && path.basename(folder).startsWith('resume-') &&
          fs.lstatSync(path.join(folder, 'current'), { throwIfNoEntry: false })?.isFile())
        throw Error('Portable cleanup interrupted')
      remove(folder, options)
    }
    const readlink = fs.readlinkSync
    fs.readlinkSync = (file, ...args) => {
      const target = readlink(file, ...args)
      if (typeof target !== 'string' || !target.includes('resume-')) return target
      if (process.env.UNCERTAIN && file === path.normalize(process.env.DESTINATION))
        return target.replace(path.sep + 'current' + path.sep, path.sep + 'new' + path.sep)
      const native = path.win32.normalize(target).replaceAll(path.win32.sep, path.sep)
      return native.replace('resume-', './resume-')
    }
    const rename = fs.renameSync
    fs.renameSync = (from, to) => {
      if (!process.env.UNCERTAIN && process.env.DESTINATION &&
          from.includes(path.sep + 'current' + path.sep) && to === path.normalize(process.env.DESTINATION))
        throw Error('Cleanup interrupted')
      rename(from, to)
    }
  `)
  const alias = temp + '/alias'
  const aliases = []
  try {
    fs.symlinkSync(dir, alias, 'dir')
    aliases.push(['open', alias + '/site/index.html', alias, dir], ['reopen', file, dir, alias])
  } catch (error) {
    if (error.syscall !== 'symlink' || !['EPERM', 'EACCES', 'ENOSYS', 'ENOTSUP'].includes(error.code)) throw error
    console.log('Directory aliases unavailable:', error.code)
  }
  for (const [cmd, dest, folder = dir, retry = dir, uncertain = ''] of [
    ['open', dir + '/state.json'], ['reopen', file],
    ...aliases,
    ['open', dir + '/state.json', dir, dir, 'yes'],
  ]) {
    if (cmd === 'reopen') workshop('close')
    const previous = JSON.parse(fs.readFileSync(dir + '/state.json'))
    const result = spawnSync(process.execPath, ['--import', cleanup, launcher, cmd, folder], {
      env: { ...env, DESTINATION: dest, UNCERTAIN: uncertain }, encoding: 'utf8', timeout: 20000,
    })
    if (result.stderr.includes('Portable cleanup interrupted')) {
      assert.equal(result.status, 1, result.stderr)
      assert.match(result.stderr, /saved.*finish publishing/i)
      assert.equal(workshop('status').url, first.url)
    } else {
      assert.equal(result.status, 0, result.stderr)
      if (uncertain) assert.match(result.stderr, /Review link changed/)
      else assert.match(result.stderr, /Cleanup interrupted/)
      assert.equal(JSON.parse(result.stdout).url, first.url)
    }
    const committed = JSON.parse(fs.readFileSync(dir + '/state.json'))
    assert.ok(committed.sequence > previous.sequence)
    assert.equal(workshop('status').ended, false)
    assertPublishedSequence(committed.sequence)
    await checkServed(committed.sequence)
    if (folder === dir && retry === dir && !uncertain) {
      const repeated = spawnSync(process.execPath, ['--import', cleanup, launcher, cmd, dir], {
        env: { ...env, DESTINATION: path.join(fs.realpathSync(dir), path.relative(dir, dest)) }, encoding: 'utf8', timeout: 20000,
      })
      assert.equal(repeated.status, 1, repeated.stderr)
      assert.match(repeated.stderr, /retry.*cleanup interrupted/i)
      assertPublishedSequence(committed.sequence)
    }
    const resumed = JSON.parse(execFileSync(process.execPath, ['--import', cleanup, launcher, 'open', retry]))
    assert.equal(resumed.url, first.url)
    assert.equal(resumed.key, first.key)
    for (const name of [dir + '/state.json', file, dir + '/site/snapshot.json']) assert.ok(fs.lstatSync(name).isFile())
    for (const folder of [dir, dir + '/site']) assert.ok(!fs.readdirSync(folder).some(name => name.startsWith('resume-')))
  }
  const lock = dir + '/session.lock'
  fs.writeFileSync(lock, String(process.pid), { flag: 'wx' })
  try {
    assert.equal(workshop('pause').listener, null)
    assert.equal(fs.readFileSync(lock, 'utf8'), String(process.pid))
  } finally {
    fs.unlinkSync(lock)
  }
  for (const outcome of ['ended', 'early', 'occupied']) {
    const retained = outcome === 'ended'
    const saved = fs.readFileSync(dir + '/state.json')
    fs.rmSync(dir + '/pause', { force: true })
    fs.unlinkSync(file)
    if (retained) fs.writeFileSync(listenerFile, JSON.stringify(live))
    const args = retained ? ['open', dir, ...route] : ['reopen', dir, ...illustrated]
    const pending = new Promise(resolve => {
      execFile(process.execPath, ['--import', barrier, launcher, ...args], {
        env: { ...env, OUTCOME: outcome }, timeout: 20000,
      }, (error, stdout, stderr) => resolve({ error, stderr }))
    })
    function resume() {
      fs.writeFileSync(release, '')
      return pending
    }
    try {
      for (let n = 0; n < 200 && !fs.existsSync(waiting); n++) await delay(25)
      assert.ok(fs.existsSync(waiting))
      await checkServed(JSON.parse(saved).sequence)
      if (retained) {
        const other = temp + '/other.html'
        fs.writeFileSync(other, '<!doctype html><title>Other review</title>')
        const opened = await fetch(origin + '/api/sessions', {
          method: 'POST', headers: { origin, 'content-type': 'application/json' },
          body: JSON.stringify({ file: other }), signal: AbortSignal.timeout(3000),
        })
        assert.equal((await opened.json()).status, 'opened')
        const response = await fetch(origin + '/api/' + pathname.split('/').at(-1) + '/end', {
          method: 'POST', headers: { origin, connection: 'close' }, signal: AbortSignal.timeout(3000),
        })
        assert.equal((await response.json()).status, 'ended')
        const result = await resume()
        assert.equal(result.error?.code, 1, result.stderr)
        assert.match(result.stderr, /review ended.*reopen/i)
      } else {
        const paused = spawnSync(process.execPath, [launcher, 'pause', dir], { env, encoding: 'utf8', timeout: 5000 })
        assert.equal(paused.status, 1, paused.stderr)
        assert.match(paused.stderr, /resuming.*retry pause/i)
        const closing = spawnSync(process.execPath, [launcher, 'close', dir], { env, encoding: 'utf8', timeout: 5000 })
        assert.equal(closing.status, 1, closing.stderr)
        assert.match(closing.stderr, /workshop is resuming/i)
        assert.match(closing.stderr, /retry close/i)
        await checkCollision(first.url, () => {
          const { port } = new URL(first.url)
          for (const cmd of ['open', 'reopen']) {
            const unavailable = spawnSync(process.execPath, [launcher, cmd, dir, ...route], {
              env: { ...env, PATH: '' }, encoding: 'utf8', timeout: 5000,
            })
            assert.equal(unavailable.status, 1, unavailable.stderr)
            assert.match(unavailable.stderr, new RegExp(`port ${port} is in use.*retry.*port is free`, 'i'))
          }
          for (const cmd of ['open', 'reopen', 'close']) {
            const other = spawnSync(process.execPath, [launcher, cmd, dir], { env, encoding: 'utf8', timeout: 5000 })
            assert.equal(other.status, 1, other.stderr)
            assert.match(other.stderr, new RegExp(`port ${port} is in use.*retry.*port is free`, 'i'))
            assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
            assert.equal(workshop('status').listener, null)
            assert.equal(fs.existsSync(dir + '/pause'), false)
          }
          return resume()
        })
      }
      assert.deepEqual(workshop('status').listener, retained ? live : null)
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
      assertPublishedSequence(JSON.parse(saved).sequence)
      assert.equal(fs.existsSync(calls), false)
    } finally {
      if (!fs.existsSync(release)) await resume()
      fs.rmSync(waiting, { force: true })
      fs.unlinkSync(release)
      if (retained) fs.unlinkSync(listenerFile)
    }
    assert.equal(workshop('reopen').url, first.url)
  }
  for (const cmd of ['open', 'reopen']) {
    const saved = fs.readFileSync(dir + '/state.json')
    fs.unlinkSync(file)
    fs.rmSync(dir + '/pause', { force: true })
    fs.writeFileSync(listenerFile, JSON.stringify(live))
    const pending = new Promise(resolve => {
      execFile(process.execPath, ['--import', barrier, launcher, cmd, dir, ...route], {
        env: { ...env, OUTCOME: 'pause' }, timeout: 20000,
      }, (error, stdout, stderr) => resolve({ error, stderr }))
    })
    try {
      for (let n = 0; n < 200 && !fs.existsSync(waiting); n++) await delay(25)
      assert.ok(fs.existsSync(waiting))
      assert.deepEqual(workshop('status').listener, live)
      await checkServed(JSON.parse(saved).sequence)
      const paused = new Promise((resolve, reject) => {
        execFile(process.execPath, [launcher, 'pause', dir], (error, stdout) => error ? reject(error) : resolve(JSON.parse(stdout)))
      })
      for (let n = 0; n < 100 && !fs.existsSync(dir + '/pause'); n++) await delay(20)
      assert.equal(fs.readFileSync(dir + '/pause', 'utf8'), String(process.pid))
      fs.unlinkSync(listenerFile)
      assert.equal((await paused).listener, null)
    } finally {
      fs.writeFileSync(release, '')
    }
    const result = await pending
    fs.unlinkSync(waiting)
    fs.unlinkSync(release)
    assert.equal(result.error?.code, 1, result.stderr)
    assert.match(result.stderr, /listener changed.*retry/i)
    assert.equal(workshop('status').listener, null)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
    assertPublishedSequence(JSON.parse(saved).sequence)
    await checkServed(JSON.parse(saved).sequence)
    assert.equal(fs.existsSync(calls), false)
  }
  for (const cmd of ['open', 'reopen']) {
    const prior = workshop('status')
    const saved = fs.readFileSync(dir + '/state.json')
    const interrupted = spawnSync(process.execPath, ['--import', barrier, launcher, cmd, dir, ...illustrated], {
      env: { ...env, OUTCOME: 'interrupted-resume' }, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(interrupted.status, 17, interrupted.stderr)
    assert.deepEqual(workshop('status'), prior)
    assert.deepEqual(workshop('pause'), prior)
    assert.equal(fs.readFileSync(dir + '/session.lock', 'utf8'), String(interrupted.pid))
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
    await checkServed(JSON.parse(saved).sequence)
    if (cmd === 'reopen') {
      await checkCollision(first.url, () => new Promise(resolve => {
        execFile(process.execPath, [launcher, 'close', dir], { timeout: 10000 },
          (error, stdout, stderr) => resolve({ error, stderr }))
      }))
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
    }
    assert.equal(workshop('close').ended, true)
    assert.equal(workshop('close').ended, true)
    assert.equal(fs.existsSync(calls), false)
  }
  const abandoned = spawnSync(process.execPath, ['--import', barrier, launcher, 'reopen', dir], {
    env: { ...env, OUTCOME: 'interrupted-resume' }, timeout: 20000,
  })
  assert.equal(abandoned.status, 17)
  const { cache } = JSON.parse(execFileSync(process.execPath, [launcher, 'readiness']))
  const { sessionOwner } = await import(pathToFileURL(path.join(cache, 'session.mjs')))
  const stale = path.join(temp, 'session.lock')
  fs.writeFileSync(stale, String(abandoned.pid), { flag: 'wx' })
  sessionOwner(temp + '/./session.lock', true)
  assert.equal(fs.existsSync(stale), false)
  const original = fs.readFileSync(dir + '/state.json')
  const contender = new Promise(resolve => {
    execFile(process.execPath, ['--import', barrier, launcher, 'reopen', dir], {
      env: { ...env, OUTCOME: 'contender', PRIOR_PID: String(abandoned.pid) }, timeout: 15000,
    }, (error, stdout, stderr) => resolve({ error, stderr }))
  })
  for (let n = 0; n < 200 && !fs.existsSync(observed); n++) await delay(25)
  assert.ok(fs.existsSync(observed))
  const recovery = execFile(process.execPath, ['--import', barrier, launcher, 'reopen', dir], {
    env: { ...env, OUTCOME: 'recover' }, timeout: 20000,
  })
  const completed = new Promise(resolve => recovery.on('exit', resolve))
  try {
    const refused = await contender
    assert.equal(refused.error?.code, 1, refused.stderr)
    assert.match(refused.stderr, /another workshop command is active/i)
    assert.equal(fs.readFileSync(lock, 'utf8'), String(recovery.pid))
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), original)
    await checkServed(JSON.parse(original).sequence)
  } finally {
    fs.writeFileSync(release, '')
    assert.equal(await completed, 0)
    fs.unlinkSync(waiting)
    fs.unlinkSync(release)
  }
  assert.equal(fs.existsSync(lock), false)
  assert.equal(workshop('status').ended, false)
  assert.equal(workshop('reopen').url, first.url)
  for (const outcome of ['interrupt', 'conflict', 'exit', 'silent', 'late-exit', 'write-failure', 'success']) {
    if (outcome !== 'interrupt' && !workshop('status').ended) workshop('close')
    fs.rmSync(exited, { force: true })
    const saved = fs.readFileSync(dir + '/state.json')
    const prior = workshop('status')
    async function checkRevision() {
      await checkServed(JSON.parse(saved).sequence)
      assertPublishedSequence(JSON.parse(saved).sequence)
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
      assert.deepEqual(workshop('status'), prior)
    }
    const args = ['--import', barrier, launcher, prior.ended ? 'reopen' : 'open', dir, ...illustrated]
    const pending = new Promise(resolve => {
      execFile(process.execPath, args, {
        env: { ...env, OUTCOME: outcome }, timeout: 20000,
      }, (error, stdout, stderr) => resolve({ error, stdout, stderr }))
    })
    let result, transition
    try {
      const marker = outcome === 'silent' ? silent : waiting
      for (let n = 0; n < 200 && !fs.existsSync(marker); n++) await delay(25)
      assert.ok(fs.existsSync(marker))
      await checkRevision()
      assert.equal(workshop('status').listener, null)
      assert.equal((await (await lifecycle()).json()).active, false)
      if (['conflict', 'silent', 'success'].includes(outcome)) {
        const paused = spawnSync(process.execPath, [launcher, 'pause', dir], { env, encoding: 'utf8', timeout: 5000 })
        assert.equal(paused.status, 1, paused.stderr)
        assert.match(paused.stderr, /resuming.*retry pause/i)
        assert.equal(fs.existsSync(dir + '/pause'), false)
        await checkRevision()
      }
      for (const cmd of ['open', 'reopen']) {
        const other = spawnSync(process.execPath, [launcher, cmd, dir, ...illustrated], { env, encoding: 'utf8', timeout: 5000 })
        assert.equal(other.status, 1, other.stderr)
        assert.match(other.stderr, /another workshop command is active/i)
      }
      assert.equal(fs.existsSync(calls), false)
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
      if (outcome === 'exit' || outcome === 'late-exit') {
        for (let n = 0; n < 100 && !fs.existsSync(exited); n++) await delay(20)
        assert.ok(fs.existsSync(exited))
        await checkRevision()
      }
      if (outcome === 'conflict') fs.writeFileSync(listenerFile, JSON.stringify(live), { flag: 'wx' })
      if (outcome === 'interrupt') {
        fs.unlinkSync(lock)
        fs.writeFileSync(lock, String(process.pid), { flag: 'wx' })
      }
      if (outcome === 'success') {
        transition = JSON.parse(execFileSync(process.execPath, ['--import', barrier, launcher, 'status', dir], {
          env: { ...env, OUTCOME: 'status' }, timeout: 7000,
        }))
      }
    } finally {
      fs.writeFileSync(release, '')
      if (outcome === 'silent') {
        assert.equal(fs.existsSync(waiting), false)
        await checkRevision()
        assert.equal(workshop('status').listener, null)
        assert.equal((await (await lifecycle()).json()).active, false)
        assert.equal(fs.existsSync(calls), false)
      }
      result = await pending
      if (outcome === 'interrupt') {
        assert.equal(fs.readFileSync(lock, 'utf8'), String(process.pid))
        fs.unlinkSync(lock)
      }
      fs.rmSync(waiting, { force: true })
      fs.unlinkSync(release)
    }
    for (const name of [dir + '/state.json', file, dir + '/site/snapshot.json']) assert.ok(fs.lstatSync(name).isFile())
    for (const folder of [dir, dir + '/site']) assert.ok(!fs.readdirSync(folder).some(name => name.startsWith('resume-')))
    if (outcome === 'success') {
      assert.ifError(result.error)
      const resumed = JSON.parse(result.stdout)
      assert.equal(transition.ended, false)
      assert.deepEqual(transition.listener, resumed.listener)
      assert.equal(resumed.listener.illustrate, true)
      assert.equal(resumed.ended, false)
      const published = JSON.parse(fs.readFileSync(dir + '/state.json'))
      assert.ok(published.sequence > JSON.parse(saved).sequence)
      assertPublishedSequence(published.sequence)
      await checkServed(published.sequence)
      assert.deepEqual(workshop('status').listener, resumed.listener)
      assert.equal((await (await lifecycle()).json()).active, true)
    } else {
      assert.equal(result.error?.code, 1, result.stderr)
      if (outcome === 'interrupt') assert.match(result.stderr, /Review write interrupted/)
      else if (outcome === 'conflict') assert.match(result.stderr, /listener is already active/)
      else assert.match(result.stderr, /listener failed to start/i)
      assert.deepEqual(workshop('status').listener, outcome === 'conflict' ? live : null)
      if (outcome === 'conflict') fs.unlinkSync(listenerFile)
      assert.equal(fs.existsSync(listenerFile), false)
      assert.equal(fs.existsSync(calls), false)
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
      assertPublishedSequence(JSON.parse(saved).sequence)
      await checkRevision()
    }
  }
  const sequenceAfterOpen = JSON.parse(fs.readFileSync(dir + '/state.json')).sequence
  for (let n = 0; n < 100 && !fs.existsSync(calls); n++) await delay(50)
  assert.equal(workshop('pause').listener, null)
  assert.equal(fs.readFileSync(calls, 'utf8'), sequenceAfterOpen + '\n')
} finally {
  if (!workshop('status').ended) workshop('close')
  fs.rmSync(temp, { recursive: true, force: true })
}
