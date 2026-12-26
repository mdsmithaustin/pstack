import { stopFixture, withReview } from './fixture.mjs'
import assert from 'node:assert/strict'
import { execFile, execFileSync, spawnSync } from 'node:child_process'
import { createHash, randomUUID } from 'node:crypto'
import fs from 'node:fs'
import { createServer } from 'node:http'
import os from 'node:os'
import { setTimeout as delay } from 'node:timers/promises'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { chromium } from 'playwright'

const fault = new URL('./publication-fault.mjs', import.meta.url).href
const scripts = path.resolve(import.meta.dirname, '../../skills/workshop/scripts')
const launcher = scripts + '/workshop.mjs'
const temp = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-missing-site-')))
const dir = path.resolve(temp, 'review')
const file = dir + '/site/index.html'
const env = { PATH: temp, HOME: temp, XDG_CACHE_HOME: process.env.XDG_CACHE_HOME || path.join(os.homedir(), '.cache') }

function checkPortableReplacement(review) {
  const staging = path.join(review, fs.readdirSync(review).find(name => name.startsWith('resume-')))
  const held = path.join(temp, 'held-portable')
  const output = path.join(review, 'site', 'snapshot.json')
  const original = fs.readFileSync(output)
  fs.renameSync(staging, held)
  fs.cpSync(held, staging, { recursive: true })
  const expected = path.join(staging, 'expected', 'site', 'snapshot.json')
  const copy = fs.readFileSync(expected)
  fs.writeFileSync(output, 'Independent output')
  for (const command of ['open', 'reopen', 'close']) {
    const result = spawnSync(process.execPath, [launcher, command, review], { encoding: 'utf8', timeout: 20000 })
    assert.equal(result.status, 1, result.stderr)
    assert.match(result.stderr, /review changed.*resume-.*retry/i)
    assert.equal(fs.readFileSync(output, 'utf8'), 'Independent output')
    assert.deepEqual(fs.readFileSync(expected), copy)
  }
  fs.writeFileSync(output, original)
  fs.rmSync(staging, { recursive: true })
  fs.renameSync(held, staging)
}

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

function editorEnv(port, stateDir) {
  return {
    ...process.env,
    LAVISH_AXI_STATE_DIR: stateDir,
    LAVISH_AXI_HOST: '127.0.0.1',
    LAVISH_AXI_LINK_HOST: '127.0.0.1',
    LAVISH_AXI_TELEMETRY: '0',
    LAVISH_AXI_PORT: port,
  }
}

const denyLock = preload('deny-lock.mjs', `
  import fs from 'node:fs'
  import path from 'node:path'
  const open = fs.openSync
  fs.openSync = (file, flags, ...args) => {
    if (flags === 'wx' && path.basename(file).startsWith('session.lock')) throw Error('Lock creation denied')
    return open(file, flags, ...args)
  }
`)

function checkLockFailure(busyPort) {
  const saved = fs.readFileSync(dir + '/state.json')
  const listener = workshop('status').listener
  for (const cmd of ['open', 'reopen', 'close']) {
    const result = spawnSync(process.execPath, ['--import', denyLock, launcher, cmd, dir], { encoding: 'utf8', timeout: 20000 })
    assert.equal(result.status, 1, result.stderr)
    assert.match(result.stderr, busyPort ? new RegExp('port ' + busyPort + ' is in use.*retry', 'i') : /Lock creation denied/)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
    assert.deepEqual(workshop('status').listener, listener)
  }
}

// Repeating close on de91fa59 reported only a failed command when Lavish took the saved port.
async function checkCollision(url, duringResume) {
  const { port, origin } = new URL(url)
  const { cache } = JSON.parse(execFileSync(process.execPath, [launcher, 'readiness']))
  const stock = process.argv[2] || cache + '/node_modules/lavish-axi/dist/cli.mjs'
  const env = editorEnv(port, temp + '/stock')
  const lavish = (...args) => execFileSync(process.execPath, [stock, ...args], { env, timeout: 20000 })
  async function processId() {
    const response = await request(origin + '/health')
    return (await response.json()).process_id
  }
  const saved = fs.readFileSync(dir + '/state.json')
  const html = temp + '/stock.html'
  fs.writeFileSync(html, '<!doctype html><title>Stock</title><h1>Stock</h1>')
  if (duringResume) stopFixture(cache, dir + '/runtime', port)
  try {
    lavish(html, '--no-open', '--no-gate')
    const id = await processId()
    assert.ok(id)
    if (duringResume) {
      const result = await duringResume()
      assert.equal(result.error?.code, 1, result.stderr)
      assert.match(result.stderr, new RegExp('port ' + port + ' is in use.*retry', 'i'))
      assert.equal(await processId(), id)
      return
    }
    checkLockFailure(port)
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
    stopFixture(cache, env.LAVISH_AXI_STATE_DIR, port)
  }
  checkLockFailure()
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

function checkConflictCopies(review, staging, target, original) {
  const name = path.relative(review, target)
  const before = path.join(staging, 'original', name)
  const proposal = path.join(staging, 'expected', name)
  const proposed = fs.readFileSync(proposal)
  const independent = fs.readFileSync(target)
  assert.notDeepEqual(independent, original)
  for (const cmd of ['open', 'reopen', 'close']) {
    assert.throws(() => execFileSync(process.execPath, [launcher, cmd, review], {
      stdio: 'pipe', timeout: 20000,
    }), /review changed.*retry/i)
    assert.deepEqual(fs.readFileSync(target), independent)
    assert.deepEqual(fs.readFileSync(before), original)
    assert.deepEqual(fs.readFileSync(proposal), proposed)
  }
}

const editProposal = preload('edit-proposed.mjs', `
  import fs from 'node:fs'
  import path from 'node:path'
  for (const method of ['linkSync', 'symlinkSync']) {
    const link = fs[method]
    fs[method] = (from, to, ...args) => {
      link(from, to, ...args)
      if (path.basename(to) === 'current')
        fs.writeFileSync(path.join(path.dirname(to), 'new', process.env.PROPOSED), 'Independent edit')
    }
  }
`)
function refuseProposal(review, name, args, flags = []) {
  const state = path.join(review, 'state.json')
  const before = fs.readFileSync(state)
  const result = spawnSync(process.execPath, [...flags, '--import', editProposal, launcher, ...args], {
    env: { ...env, PROPOSED: name }, encoding: 'utf8', timeout: 20000,
  })
  assert.equal(result.status, 1, result.stderr)
  assert.match(result.stderr, /review changed.*retry/i)
  const staging = path.join(review, fs.readdirSync(review).find(entry => entry.startsWith('resume-')))
  const output = path.join(staging, 'new', name)
  const expected = fs.readFileSync(path.join(staging, 'expected', name))
  assert.notEqual(expected.toString(), 'Independent edit')
  assert.equal(fs.readFileSync(output, 'utf8'), 'Independent edit')
  assert.deepEqual(fs.readFileSync(path.join(staging, 'original', 'state.json')), before)
  assert.deepEqual(fs.readFileSync(state), before)
  fs.writeFileSync(output, expected)
}

async function checkPublicationConflicts() {
  const intervene = preload('edit-during-copy.mjs', `
    import fs from 'node:fs'
    import path from 'node:path'
    const dest = path.resolve(process.env.DEST)
    const write = fs.writeFileSync
    const copy = fs.copyFileSync
    const rename = fs.renameSync
    fs.renameSync = (from, to) => {
      if (process.env.MODE === 'displace' && path.resolve(from) === dest) {
        write(dest + '.other', 'Independent edit')
        rename(dest + '.other', dest)
      }
      rename(from, to)
    }
    function edit() {
      if (process.env.MODE === 'replace') {
        copy(dest, dest + '.other')
        fs.renameSync(dest + '.other', dest)
      } else write(dest, 'Independent edit')
    }
    const link = fs.linkSync
    fs.linkSync = (from, to) => {
      if (process.env.MODE === 'link' && path.resolve(from) === dest && to.endsWith(path.join('old', 'site', 'snapshot.json'))) {
        copy(dest, dest + '.other')
        fs.renameSync(dest + '.other', dest)
        fs.linkSync = link
      }
      return link(from, to)
    }
    const open = fs.openSync
    let walkthrough
    fs.openSync = (file, ...args) => {
      const fd = open(file, ...args)
      if (args[0] === 'wx' && typeof file === 'string' && file.endsWith(path.join('new', 'site', 'walkthrough.html.new'))) walkthrough = fd
      return fd
    }
    const writeSync = fs.writeSync
    fs.writeSync = (file, ...args) => {
      const count = writeSync(file, ...args)
      if (process.env.MODE === 'prepare' && file === walkthrough) {
        walkthrough = undefined
        fs.appendFileSync(dest, ' ')
      }
      return count
    }
    fs.copyFileSync = (source, file, ...args) => {
      if (path.basename(file) === path.basename(dest) && path.basename(path.dirname(file)).startsWith('resume-')) {
        if (process.env.MODE === 'partial') {
          write(file, 'partial')
          throw Error('Interrupted copy')
        }
        copy(source, file, ...args)
        if (process.env.MODE !== 'displace') edit()
      } else copy(source, file, ...args)
    }
  `)
  const review = path.join(temp, 'publication')
  const dest = path.join(review, 'site', 'snapshot.json')
  const run = (...args) => JSON.parse(execFileSync(process.execPath, ['--import', fault, launcher, ...args], { stdio: 'pipe', timeout: 20000 }))
  let info = run('open', review, scripts + '/workshop/example.json')
  const proposal = path.join(temp, 'revision.json')
  function revise(title) {
    fs.writeFileSync(proposal, JSON.stringify({ key: info.key, changes: [['/title', title]], reply: 'Updated.' }))
  }
  function interrupt(mode, target) {
    const result = spawnSync(process.execPath, ['--import', intervene, launcher, 'revise', review, proposal], {
      env: { ...env, DEST: target, MODE: mode }, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(result.status, 1, result.stderr)
    return result.stderr
  }
  await withReview(review, review, info.url, () => run('close', review), async () => {
    const state = path.join(review, 'state.json')
    revise('Prepared revision')
    const before = fs.readFileSync(state)
    const round = path.join(review, 'r1.json')
    fs.mkdirSync(round)
    try {
      assert.throws(() => run('revise', review, proposal), /EISDIR/)
      assert.deepEqual(fs.readFileSync(state), before)
    } finally {
      fs.rmdirSync(round)
    }
    fs.mkdirSync(state + '.blocked')
    try {
      assert.throws(() => run('revise', review, proposal), /could not publish/i)
    } finally {
      fs.rmdirSync(state + '.blocked')
    }
    const prepared = fs.readFileSync(round)
    fs.appendFileSync(round, ' ')
    assert.throws(() => run('revise', review, proposal), /review changed.*r1\.json/i)
    assert.deepEqual(fs.readFileSync(round), Buffer.concat([prepared, Buffer.from(' ')]))
    assert.deepEqual(fs.readFileSync(state), before)
    fs.writeFileSync(round, prepared)
    fs.renameSync(round, round + '.held')
    fs.writeFileSync(round, prepared)
    assert.throws(() => run('revise', review, proposal), /review changed.*r1\.json/i)
    assert.deepEqual(fs.readFileSync(round), prepared)
    fs.renameSync(round + '.held', round)
    refuseProposal(review, 'brief.md', ['revise', review, proposal])
    info = run('open', review)
    for (const [mode, target] of [['prepare', state], ['prepare', dest], ['link', dest]]) {
      const saved = fs.readFileSync(state)
      const bytes = fs.readFileSync(target)
      const entry = fs.statSync(target, { bigint: true })
      assert.match(interrupt(mode, target), /review changed.*retry/i)
      const staging = path.join(review, fs.readdirSync(review).find(name => name.startsWith('resume-')))
      const name = path.relative(review, target)
      assert.deepEqual(fs.readFileSync(path.join(staging, 'original', name)), bytes)
      const proposed = JSON.parse(fs.readFileSync(path.join(staging, 'expected', name)))
      assert.equal(proposed.draft.title, 'Prepared revision')
      if (mode === 'link') {
        assert.notEqual(fs.statSync(target, { bigint: true }).ino, entry.ino)
        assert.deepEqual(fs.readFileSync(target), bytes)
        fs.appendFileSync(target, ' ')
      } else {
        assert.deepEqual(fs.readFileSync(target), Buffer.concat([bytes, Buffer.from(' ')]))
      }
      checkConflictCopies(review, staging, target, bytes)
      fs.writeFileSync(target, bytes)
      assert.deepEqual(fs.readFileSync(state), saved)
      info = run('open', review)
      assert.equal(fs.existsSync(staging), false)
      assert.equal(info.proposal, false)
    }
    fs.writeFileSync(dest + '.new', 'Unrelated file')
    assert.match(interrupt('partial', dest), /review was saved.*Interrupted copy/i)
    const staging = path.join(review, fs.readdirSync(review).find(name => name.startsWith('resume-')))
    assert.equal(fs.readFileSync(path.join(staging, 'snapshot.json'), 'utf8'), 'partial')
    checkPortableReplacement(review)
    info = run('open', review)
    assert.equal(JSON.parse(fs.readFileSync(info.design)).title, 'Prepared revision')
    assert.equal(fs.existsSync(staging), false)
    fs.mkdirSync(state + '.new')
    revise('Subsequent revision')
    const leftover = path.join(review, 'r' + (JSON.parse(fs.readFileSync(state)).rounds.length + 1) + '.json.new')
    fs.writeFileSync(leftover, 'Interrupted proposal')
    info = run('revise', review, proposal)
    assert.equal(fs.readFileSync(leftover, 'utf8'), 'Interrupted proposal')
    assert.equal(JSON.parse(fs.readFileSync(info.design)).title, 'Subsequent revision')
    assert.equal(fs.readFileSync(dest + '.new', 'utf8'), 'Unrelated file')
    fs.rmdirSync(state + '.new')
    fs.unlinkSync(dest + '.new')
    for (const name of ['site/index.html', 'proposal.md']) {
      const target = path.join(review, name)
      fs.unlinkSync(target)
      revise('Recover ' + name)
      assert.match(interrupt('partial', target), /review was saved.*Interrupted copy/i)
      const staging = path.join(review, fs.readdirSync(review).find(entry => entry.startsWith('resume-')))
      const expected = fs.readFileSync(path.join(staging, 'expected', name))
      assert.equal(fs.existsSync(target), false)
      assert.equal(fs.readFileSync(path.join(staging, path.basename(name)), 'utf8'), 'partial')
      run('close', review)
      assert.deepEqual(fs.readFileSync(target), expected)
      const displaced = fs.readdirSync(review).find(entry => entry.startsWith(path.basename(name) + '.displaced-'))
      assert.equal(fs.readFileSync(path.join(review, displaced), 'utf8'), 'partial')
      assert.equal(fs.existsSync(staging), false)
      info = run('reopen', review)
    }
    for (const recovery of [false, true]) {
      for (const mode of ['edit', 'missing', 'replace', 'displace']) {
        const title = 'Updated ' + randomUUID()
        revise(title)
        const previous = fs.readFileSync(dest)
        if (recovery) {
          fs.mkdirSync(dest + '.blocked')
          assert.throws(() => run('revise', review, proposal), /review was saved/i)
          fs.rmdirSync(dest + '.blocked')
        }
        if (mode === 'missing') fs.unlinkSync(dest)
        const args = recovery ? ['reopen', review] : ['revise', review, proposal]
        const failed = spawnSync(process.execPath, ['--import', intervene, launcher, ...args], {
          env: { ...env, DEST: dest, MODE: mode }, encoding: 'utf8', timeout: 20000,
        })
        assert.equal(failed.status, 1, failed.stderr)
        assert.match(failed.stderr, /review changed.*snapshot\.json.*retry/i)
        const staging = path.join(review, fs.readdirSync(review).find(name => name.startsWith('resume-')))
        const expected = path.join(staging, 'expected', 'site', 'snapshot.json')
        const committed = fs.readFileSync(expected)
        const entry = fs.statSync(dest, { bigint: true })
        for (const retry of ['open', 'reopen']) {
          assert.throws(() => run(retry, review), /review changed.*snapshot\.json.*retry/i)
          assert.equal(fs.statSync(dest, { bigint: true }).ino, entry.ino)
          assert.deepEqual(fs.readFileSync(dest), mode === 'replace' ? previous : Buffer.from('Independent edit'))
          assert.deepEqual(fs.readFileSync(expected), committed)
          if (recovery || mode !== 'missing')
            assert.deepEqual(fs.readFileSync(path.join(staging, 'original', 'site', 'snapshot.json')), previous)
        }
        fs.unlinkSync(dest)
        info = run('reopen', review)
        assert.equal(JSON.parse(fs.readFileSync(info.design)).title, title)
        assert.equal(fs.existsSync(staging), false)
        assert.equal(fs.existsSync(dest + '.new'), false)
      }
    }
  })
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
        fs.readFileSync = read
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
await withReview(temp, dir, first.url, () => workshop('close'), async () => {
  execFileSync(process.execPath, ['--input-type=module', '-e',
    'const { checkFailedWrites } = await import(process.argv[1]); await checkFailedWrites(process.argv[2], process.argv[3])',
    new URL('./fixture.mjs', import.meta.url).href, JSON.parse(execFileSync(process.execPath, [launcher, 'readiness'])).cache, dir])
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
      fs.utimesSync(listenerFile, new Date(), new Date())
      assert.deepEqual(workshop(cmd, ...route).listener, live)
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), active)
    }
  } finally {
    fs.unlinkSync(listenerFile)
  }
  const capturePath = '/references/' + JSON.parse(fs.readFileSync(dir + '/state.json')).walkthrough[0].sha256 + '.png'
  const image = dir + capturePath
  const publishedImage = dir + '/site' + capturePath
  fs.renameSync(image, image + '.saved')
  try {
    const reopened = workshop('reopen')
    assert.equal(reopened.url, first.url)
    assert.equal(reopened.key, first.key)
    assert.deepEqual(fs.readFileSync(publishedImage), fs.readFileSync(image + '.saved'))
  } finally {
    fs.renameSync(image + '.saved', image)
  }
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
        ...options, execArgv: [...options.execArgv, '--import', import.meta.url, ...(process.env.DELIVERY ? ['--import', process.env.DELIVERY] : [])],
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
  fs.renameSync(image, image + '.saved')
  fs.renameSync(publishedImage, publishedImage + '.saved')
  try {
    publicationFailure('open', /ENOENT.*\.png/)
  } finally {
    fs.renameSync(publishedImage + '.saved', publishedImage)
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
      if (to === ${JSON.stringify(dir + '/state.json')} ||
          (from === ${JSON.stringify(dir + '/state.json')} && !fs.lstatSync(from).isSymbolicLink())) beforeWrite()
      rename(from, to)
    }
    const install = fs.symlinkSync
    fs.symlinkSync = (from, to, type) => {
      install(from, to, type)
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
      if (outcome === 'restore' && path.resolve(to) === path.resolve(process.env.OUTPUT)) hold()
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
  function recoveryCopies(folder) {
    return ['original', 'expected'].map(version => fs.readFileSync(path.join(folder, version, 'state.json')))
  }
  function checkReplacement(folder, name) {
    const file = path.join(folder, name)
    const held = path.join(temp, 'held-link')
    const copies = recoveryCopies(folder)
    const linked = fs.lstatSync(file).isSymbolicLink()
    fs.renameSync(file, held)
    if (linked) fs.symlinkSync(temp, file, 'dir')
    else fs.copyFileSync(held, file)
    const replacement = fs.lstatSync(file)
    assert.throws(() => workshop('open'), /review changed/i)
    assert.equal(fs.lstatSync(file).ino, replacement.ino)
    assert.deepEqual(recoveryCopies(folder), copies)
    fs.unlinkSync(file)
    fs.renameSync(held, file)
  }
  const preparation = preload('preparation.mjs', `
    import fs from 'node:fs'
    import path from 'node:path'
    const { openSync, writeFileSync: write, writeSync, symlinkSync } = fs
    fs.symlinkSync = (from, to, ...args) => {
      if (process.env.STEP === 'prepared' && path.basename(to) === 'current') process.exit(17)
      return symlinkSync(from, to, ...args)
    }
    let marker, markerPath, target
    fs.openSync = (file, ...args) => {
      const fd = openSync(file, ...args)
      if (args[0] === 'wx' && typeof file === 'string' && file.endsWith('/' + process.env.STEP + '.new')) target = fd
      if (typeof file === 'string' && file.endsWith('/site-owner.new')) {
        marker = fd
        markerPath = file
      }
      return fd
    }
    let partial = false
    fs.writeSync = (file, data, ...args) => {
      if (process.env.STEP.startsWith('owner-') && file === marker) {
        if (!partial) {
          partial = true
          return writeSync(file, data.subarray(0, 4))
        }
        marker = undefined
        if (process.env.STEP === 'owner-edit') write(markerPath, 'Edit')
        else if (process.env.STEP !== 'owner-error') process.exit(17)
        throw Object.assign(Error('Interrupted ownership write'), { code: 'ENOSPC' })
      }
      if (file === target && ['original/', 'expected/', 'new/'].some(prefix => process.env.STEP.startsWith(prefix))) {
        writeSync(file, data.subarray(0, 5))
        process.exit(17)
      }
      return writeSync(file, data, ...args)
    }
    for (const method of ['renameSync', 'linkSync']) {
      const install = fs[method]
      fs[method] = (from, to) => {
        if (process.env.STEP === 'unrenamed' && from.endsWith('/new/brief.md.new')) process.exit(17)
        if (process.env.STEP.startsWith('collision:') && to.endsWith('/' + process.env.STEP.slice(10)))
          write(to, 'Independent destination', { flag: 'wx' })
        install(from, to)
        if (path.basename(to) === ({ old: 'current', new: 'publish' })[process.env.STEP]) process.exit(17)
        if (process.env.STEP.startsWith('complete:') && to.endsWith('/' + process.env.STEP.slice(9))) process.exit(17)
        if (to.endsWith(path.join('new', 'state.json')) && process.env.STEP === 'state') process.exit(17)
        if (path.basename(from) === 'site' && path.basename(to) === process.env.STEP) process.exit(17)
      }
    }
  `)
  const folders = [dir, dir + '/site']
  for (const folder of folders) {
    fs.mkdirSync(folder + '/resume-unused')
    fs.writeFileSync(folder + '/resume-unused/preparing', 'unrelated')
    fs.writeFileSync(folder + '/resume-unused/current', 'old')
    fs.writeFileSync(folder + '/resume-unused/transaction', fs.realpathSync(folder + '/resume-unused'))
  }
  for (const version of ['expected', 'new', 'original']) for (const name of ['state.json', 'site/snapshot.json']) {
    const before = fs.readFileSync(dir + '/state.json')
    const result = spawnSync(process.execPath, ['--import', preparation, launcher, 'open', dir], {
      env: { ...env, STEP: 'collision:' + version + '/' + name }, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(result.status, 1, result.stderr)
    assert.match(result.stderr, /review changed/i)
    const staging = path.join(dir, fs.readdirSync(dir).find(entry => entry.startsWith('resume-') && entry !== 'resume-unused'))
    const dest = path.join(staging, version, name)
    assert.equal(fs.readFileSync(dest, 'utf8'), 'Independent destination')
    const prepared = fs.readFileSync(dest + '.new')
    assert.ok(prepared.length)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), before)
    fs.unlinkSync(dest)
    assert.equal(workshop('open').url, first.url)
    assert.equal(fs.existsSync(staging), false)
  }
  const replacePartial = preload('replace-partial.mjs', `
    import fs from 'node:fs'
    import path from 'node:path'
    const { readFileSync, readdirSync } = fs
    const output = process.env.OUTPUT
    let checked = false
    fs.readFileSync = (file, ...args) => {
      const bytes = readFileSync(file, ...args)
      if (file === output) checked = true
      return bytes
    }
    fs.readdirSync = (folder, ...args) => {
      if (checked && folder === path.dirname(output)) {
        fs.readdirSync = readdirSync
        if (process.env.REPLACE) fs.renameSync(output, process.env.REPLACE)
        fs.writeFileSync(output, 'Independent partial')
      }
      return readdirSync(folder, ...args)
    }
  `)
  for (const name of ['brief.md', 'site/app.js']) {
    const result = spawnSync(process.execPath, ['--import', preparation, launcher, 'open', dir], {
      env: { ...env, STEP: 'new/' + name }, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(result.status, 17, result.stderr)
    const staging = path.join(dir, fs.readdirSync(dir).find(entry => entry.startsWith('resume-') && entry !== 'resume-unused'))
    const output = path.join(staging, 'new', name + '.new')
    const prior = new Set(fs.readdirSync(dir))
    const recovered = JSON.parse(execFileSync(process.execPath, ['--import', replacePartial, launcher, 'open', dir], {
      env: { ...env, OUTPUT: output, REPLACE: name === 'brief.md' ? path.join(temp, 'held-partial') : '' }, timeout: 20000,
    }))
    assert.equal(recovered.url, first.url)
    const retained = fs.readdirSync(dir).find(entry => !prior.has(entry) && entry.includes(path.basename(output) + '.displaced-'))
    assert.ok(retained)
    assert.equal(fs.readFileSync(path.join(dir, retained), 'utf8'), 'Independent partial')
  }
  const interruptDisplacement = preload('interrupt-displacement.mjs', `
    import fs from 'node:fs'
    import path from 'node:path'
    const { readdirSync, renameSync } = fs
    fs.readdirSync = (folder, ...args) => {
      const entries = readdirSync(folder, ...args)
      return folder === path.dirname(process.env.OUTPUT) ? entries.sort() : entries
    }
    fs.renameSync = (from, to) => {
      if (from === process.env.OUTPUT) process.exit(18)
      renameSync(from, to)
    }
  `)
  for (const [name, command, linked] of [
    ['brief.md', 'open', true], ['site/snapshot.json', 'reopen', true],
    ['state.json', 'close', false], ['site/index.html', 'open', false],
  ]) {
    const before = fs.readFileSync(dir + '/state.json')
    const firstStop = spawnSync(process.execPath, ['--import', preparation, launcher, 'open', dir], {
      env: { ...env, STEP: (linked ? 'complete:' : '') + 'new/' + name }, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(firstStop.status, 17, firstStop.stderr)
    const staging = path.join(dir, fs.readdirSync(dir).find(entry => entry.startsWith('resume-') && entry !== 'resume-unused'))
    const output = path.join(staging, 'new', name)
    const reference = path.join(staging, 'expected', name)
    const bytes = fs.readFileSync(reference)
    const temporary = output + '.new'
    const identity = fs.statSync(temporary, { bigint: true })
    const secondStop = spawnSync(process.execPath, ['--import', interruptDisplacement, launcher, command, dir], {
      env: { ...env, OUTPUT: temporary }, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(secondStop.status, 18, secondStop.stderr)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), before)
    assert.deepEqual(fs.readFileSync(reference), bytes)
    assert.deepEqual(fs.readFileSync(temporary), linked ? bytes : bytes.subarray(0, 5))
    if (linked) assert.equal(fs.statSync(output, { bigint: true }).ino, identity.ino)
    else assert.equal(fs.existsSync(output), false)
    const recovered = workshop(command)
    assert.equal(fs.existsSync(staging), false)
    const retained = fs.readdirSync(dir).find(entry => entry.includes('.displaced-') && fs.lstatSync(path.join(dir, entry), { bigint: true }).ino === identity.ino)
    assert.ok(retained)
    assert.deepEqual(fs.readFileSync(path.join(dir, retained)), linked ? bytes : bytes.subarray(0, 5))
    assert.equal((command === 'close' ? workshop('reopen') : recovered).url, first.url)
  }
  for (const [step, command] of [
    ['original/state.json', 'open'], ['original/site/snapshot.json', 'reopen'],
    ['expected/brief.md', 'close'], ['expected/site/index.html', 'open'],
    ['complete:expected/state.json', 'reopen'], ['complete:expected/site/app.js', 'close'],
    ['complete:original/brief.md', 'open'], ['complete:original/site/snapshot.json', 'reopen'],
  ]) {
    const result = spawnSync(process.execPath, ['--import', preparation, launcher, 'open', dir], {
      env: { ...env, STEP: step }, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(result.status, 17, result.stderr)
    const staging = path.join(dir, fs.readdirSync(dir).find(name => name.startsWith('resume-') && name !== 'resume-unused'))
    const complete = step.startsWith('complete:')
    const [version, ...parts] = step.replace(/^complete:/, '').split('/')
    const reference = path.join(staging, version, ...parts) + (complete ? '' : '.new')
    const written = fs.readFileSync(reference)
    if (!complete) assert.equal(written.length, 5)
    assert.equal(fs.existsSync(path.join(staging, version === 'original' ? 'old' : 'new', ...parts)), false)
    const edit = Buffer.from('Independent ' + randomUUID())
    fs.unlinkSync(reference)
    fs.writeFileSync(reference, edit)
    if (complete && version === 'original') {
      assert.throws(() => workshop(command), /review changed/i)
      assert.deepEqual(fs.readFileSync(reference), edit)
      assert.deepEqual(fs.readFileSync(path.join(dir, ...parts)), written)
      fs.writeFileSync(reference, written)
    }
    const { ino } = fs.statSync(reference, { bigint: true })
    workshop(command)
    assert.equal(fs.existsSync(staging), false)
    const displaced = fs.readdirSync(dir).find(name => name.includes('.displaced-') && fs.lstatSync(path.join(dir, name), { bigint: true }).ino === ino)
    assert.ok(displaced)
    assert.deepEqual(fs.readFileSync(path.join(dir, displaced)), complete && version === 'original' ? written : edit)
    if (command === 'close') assert.equal(workshop('reopen').url, first.url)
  }
  {
    const before = fs.readFileSync(dir + '/state.json')
    const interrupted = spawnSync(process.execPath, ['--import', preparation, launcher, 'open', dir], {
      env: { ...env, STEP: 'owner-edit' }, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(interrupted.status, 1, interrupted.stderr)
    assert.match(interrupted.stderr, /review changed.*site-owner.new/i)
    const staging = path.join(dir, fs.readdirSync(dir).find(name => name.startsWith('resume-') && name !== 'resume-unused'))
    const marker = path.join(staging, 'site-owner.new')
    assert.equal(fs.readFileSync(marker, 'utf8'), 'Edit')
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), before)
    fs.unlinkSync(marker)
    assert.equal(workshop('open').url, first.url)
  }
  for (const step of ['state', 'prepared', 'unrenamed', 'old', 'new', 'original/state.json', 'original/site/snapshot.json',
    'new/state.json', 'new/brief.md', 'new/site/app.js', 'expected/site/index.html', 'owner-exit', 'owner-error', 'owner-partial']) {
    const before = fs.readFileSync(dir + '/state.json')
    const interrupted = spawnSync(process.execPath, ['--import', preparation, launcher, 'open', dir], {
      env: { ...env, STEP: step }, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(interrupted.status, step === 'owner-error' ? 1 : 17, interrupted.stderr)
    if (step === 'owner-error') assert.match(interrupted.stderr, /Interrupted ownership write/)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), before)
    assertPublishedSequence(JSON.parse(before).sequence)
    if (step === 'unrenamed' || step.startsWith('new/')) {
      const staging = path.join(dir, fs.readdirSync(dir).find(name => name.startsWith('resume-') && name !== 'resume-unused'))
      const name = step === 'unrenamed' ? 'brief.md' : step.slice(4)
      const output = path.join(staging, 'new', name + '.new')
      const reference = path.join(staging, 'expected', name)
      const expected = fs.readFileSync(reference)
      const written = fs.readFileSync(output)
      assert.deepEqual(written, step === 'unrenamed' ? expected : expected.subarray(0, 5))
      fs.writeFileSync(output, 'Independent edit')
      for (const command of ['open', 'reopen', 'close']) {
        assert.throws(() => workshop(command), /review changed.*[.]new/i)
        assert.equal(fs.readFileSync(output, 'utf8'), 'Independent edit')
        assert.deepEqual(fs.readFileSync(reference), expected)
        assert.deepEqual(fs.readFileSync(dir + '/state.json'), before)
      }
      fs.writeFileSync(output, written)
    }
    if (step === 'old') {
      const staging = path.join(dir, fs.readdirSync(dir).find(name => name.startsWith('resume-') && name !== 'resume-unused'))
      for (const name of ['old/assets', 'new/assets', 'current', 'publish']) checkReplacement(staging, name)
    }
    if (step === 'state' || step === 'prepared') {
      const staging = path.join(dir, fs.readdirSync(dir).find(name => name.startsWith('resume-') && name !== 'resume-unused'))
      const copies = step === 'prepared' && recoveryCopies(staging)
      const independent = path.join(staging, 'new', 'site', 'independent')
      fs.writeFileSync(independent, 'Keep')
      assert.throws(() => workshop('open'), /review changed.*independent/i)
      assert.equal(fs.readFileSync(independent, 'utf8'), 'Keep')
      if (copies) assert.deepEqual(recoveryCopies(staging), copies)
      assert.ok(fs.existsSync(path.join(staging, 'preparing')))
      fs.unlinkSync(independent)
      for (const name of copies ? ['brief.md', 'site/index.html', 'site/app.js'] : ['state.json']) {
        const output = path.join(staging, 'new', name)
        const reference = path.join(staging, 'expected', name)
        const expected = fs.readFileSync(reference)
        fs.writeFileSync(output, 'Independent edit')
        for (const command of ['open', 'reopen', 'close']) {
          assert.throws(() => workshop(command), /review changed/i)
          assert.equal(fs.readFileSync(output, 'utf8'), 'Independent edit')
          assert.deepEqual(fs.readFileSync(reference), expected)
          if (copies) assert.deepEqual(recoveryCopies(staging), copies)
          assert.deepEqual(fs.readFileSync(dir + '/state.json'), before)
        }
        fs.writeFileSync(output, expected)
      }
    }
    if (step === 'owner-exit') {
      const staging = path.join(dir, fs.readdirSync(dir).find(name => name.startsWith('resume-') && name !== 'resume-unused'))
      const copies = recoveryCopies(staging)
      const partial = fs.readFileSync(staging + '/site-owner.new')
      fs.unlinkSync(staging + '/site-owner.new')
      for (const name of ['site-owner.new', 'site-owner']) {
        const marker = path.join(staging, name)
        const edit = Buffer.from('Independent ' + randomUUID())
        fs.writeFileSync(marker, edit, { flag: 'wx' })
        for (const command of ['open', 'reopen', 'close']) {
          assert.throws(() => workshop(command), /review changed.*site-owner/i)
          assert.deepEqual(fs.readFileSync(marker), edit)
          assert.deepEqual(recoveryCopies(staging), copies)
          assert.deepEqual(fs.readFileSync(dir + '/state.json'), before)
        }
        fs.unlinkSync(marker)
      }
      fs.writeFileSync(staging + '/site-owner.new', partial)
    }
    let unowned
    if (step === 'owner-partial') {
      const name = fs.readdirSync(dir).find(entry => entry.startsWith('resume-') && entry !== 'resume-unused')
      const staging = path.join(dir, name)
      unowned = path.join(dir, 'site', name)
      fs.renameSync(staging + '/assets', unowned)
      fs.renameSync(staging + '/site-owner.new', staging + '/site-owner')
    }
    const resumed = workshop('open')
    assert.equal(resumed.url, first.url)
    assert.equal(resumed.key, first.key)
    const committed = JSON.parse(fs.readFileSync(dir + '/state.json'))
    assert.ok(committed.sequence > JSON.parse(before).sequence)
    assertPublishedSequence(committed.sequence)
    if (unowned) fs.rmdirSync(unowned)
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
      fs.utimesSync(listenerFile, new Date(), new Date())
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
  const secondLink = preload('second-link.mjs', `
    import fs from 'node:fs'
    import path from 'node:path'
    const { symlinkSync, linkSync } = fs
    let denied = false
    fs.symlinkSync = (target, dest, type) => {
      if (!dest.endsWith('/new/assets')) return symlinkSync(target, dest, type)
      if (!fs.lstatSync(path.resolve(dest, '../../old/assets')).isSymbolicLink()) throw Error('Missing first link')
      denied = true
      throw Object.assign(Error('Link creation denied'), { code: 'EACCES', syscall: 'symlink' })
    }
    fs.linkSync = (from, to) => {
      if (denied && path.basename(to) === 'current') process.exit(17)
      linkSync(from, to)
    }
  `)
  for (const cmd of ['open', 'reopen', 'close']) {
    const before = fs.readFileSync(dir + '/state.json')
    const interrupted = spawnSync(process.execPath, ['--import', secondLink, launcher, 'open', dir], {
      env, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(interrupted.status, 17, interrupted.stderr)
    const staging = path.join(dir, fs.readdirSync(dir).find(name => name.startsWith('resume-')))
    assert.equal(fs.lstatSync(staging + '/current', { throwIfNoEntry: false }), undefined)
    const copies = recoveryCopies(staging)
    const link = staging + '/old/assets'
    const target = fs.readlinkSync(link)
    fs.unlinkSync(link)
    fs.symlinkSync(temp, link, 'dir')
    assert.throws(() => workshop(cmd), /review changed.*old\/assets/i)
    assert.equal(fs.readlinkSync(link), temp)
    assert.deepEqual(recoveryCopies(staging), copies)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), before)
    fs.unlinkSync(link)
    fs.symlinkSync(target, link, 'dir')
    const result = workshop(cmd)
    assert.equal(fs.existsSync(staging), false)
    if (cmd === 'close') assert.equal(result.ended, true)
    const resumed = cmd === 'close' ? workshop('reopen') : result
    assert.equal(resumed.url, first.url)
    assert.equal(resumed.key, first.key)
    assertPublishedSequence(JSON.parse(fs.readFileSync(dir + '/state.json')).sequence)
  }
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
      const install = fs.linkSync
      fs.linkSync = (from, to) => {
        if (process.env.REFUSE_COMMIT && path.basename(from) === 'publish') throw Error('Commit refused')
        if (process.env.BLOCK_SNAPSHOT && path.basename(from) === 'snapshot.json' &&
            to === ${JSON.stringify(dir + '/site/snapshot.json')}) throw Error('Snapshot is busy')
        install(from, to)
        if (path.basename(to) === process.env.INTERRUPT_AFTER && !to.includes(path.sep + 'old' + path.sep) &&
            (path.basename(from) === 'publish' || path.basename(from) === 'snapshot.json')) process.exit(17)
      }
    }
  `)
  for (const [name, flags] of [['state.json', []], ['site/app.js', ['--import', denied]]]) {
    refuseProposal(dir, name, ['open', dir], flags)
    assert.equal(workshop('open').url, first.url)
  }
  const interruptedCleanup = preload('displaced-link.mjs', `
    import fs from 'node:fs'
    const { linkSync, unlinkSync } = fs
    const { OUTPUT, STEP } = process.env
    fs.linkSync = (from, to) => {
      if (STEP === 'rollback' && to === OUTPUT && from.includes('/current/')) throw Error('Install failed')
      linkSync(from, to)
    }
    fs.unlinkSync = file => {
      if (file.startsWith(OUTPUT + '.displaced-') && fs.lstatSync(file).isSymbolicLink()) {
        if (STEP === 'error') throw Error('Link cleanup interrupted')
        process.exit(17)
      }
      unlinkSync(file)
    }
  `)
  for (const step of ['installed', 'rollback', 'error']) {
    const output = step === 'rollback' ? dir + '/state.json' : file
    const result = spawnSync(process.execPath, ['--import', interruptedCleanup, launcher, 'open', dir], {
      env: { ...env, OUTPUT: output, STEP: step }, encoding: 'utf8', timeout: 20000,
    })
    if (step === 'error') assert.match(result.stderr, /Link cleanup interrupted/)
    else assert.equal(result.status, 17, result.stderr)
    const folder = path.dirname(output)
    const displaced = path.join(folder, fs.readdirSync(folder).find(name => name.startsWith(path.basename(output) + '.displaced-')))
    assert.ok(fs.lstatSync(displaced).isSymbolicLink())
    assert.equal(fs.lstatSync(output).isSymbolicLink(), step === 'rollback')
    assert.equal(workshop('reopen').url, first.url)
    assert.ok(fs.lstatSync(output).isFile())
    assert.equal(fs.lstatSync(displaced, { throwIfNoEntry: false }), undefined)
    assertPublishedSequence(JSON.parse(fs.readFileSync(dir + '/state.json')).sequence)
  }
  const displaced = preload('displaced.mjs', `
    import fs from 'node:fs'
    import { execFileSync } from 'node:child_process'
    const rename = fs.renameSync
    fs.renameSync = (from, to) => {
      rename(from, to)
      if (from !== process.env.OUTPUT || !to.includes('.displaced-')) return
      const status = execFileSync(process.execPath, [${JSON.stringify(launcher)}, 'status', ${JSON.stringify(dir)}], { timeout: 15000 })
      fs.writeFileSync(${JSON.stringify(temp + '/during.json')}, status)
      if (fs.existsSync(from)) throw Error('Status changed a displaced output')
      process.exit(17)
    }
  `)
  for (const [command, flags, name, retry] of [
    ['open', [], 'state.json', 'open'],
    ['reopen', ['--import', denied], 'state.json', 'reopen'],
    ['open', [], 'site/snapshot.json', 'open'],
    ['close', [], 'state.json', 'close'],
  ]) {
    const before = workshop('status')
    const dest = path.join(dir, name)
    const original = fs.readFileSync(dest)
    const interrupted = spawnSync(process.execPath, [...flags, '--import', displaced, launcher, command, dir], {
      env: { ...process.env, OUTPUT: dest }, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(interrupted.status, 17, interrupted.stderr)
    assert.deepEqual(JSON.parse(fs.readFileSync(temp + '/during.json')), before)
    assert.deepEqual(workshop('status'), before)
    assert.equal(fs.existsSync(dest), false)
    const folder = path.dirname(dest)
    const copy = fs.readdirSync(folder).find(file => file.startsWith(path.basename(dest) + '.displaced-'))
    assert.deepEqual(fs.readFileSync(path.join(folder, copy)), original)
    if (name === 'state.json') {
      const owner = path.join(dir, fs.readdirSync(dir).find(file => file.startsWith('session.lock.displaced-')))
      fs.renameSync(owner, owner + '.saved')
      fs.writeFileSync(owner, fs.readFileSync(dir + '/session.lock'))
      try {
        const refused = spawnSync(process.execPath, [launcher, 'status', dir], { encoding: 'utf8', timeout: 20000 })
        assert.equal(refused.status, 1, refused.stderr)
        assert.match(refused.stderr, /open a new workshop/i)
        assert.equal(fs.existsSync(dest), false)
      } finally {
        fs.renameSync(owner + '.saved', owner)
      }
    }
    const unrelated = dest + '.displaced-' + randomUUID()
    fs.writeFileSync(unrelated, 'Independent copy')
    const recovered = workshop(retry)
    assert.equal(recovered.url, first.url)
    assert.equal(recovered.ended, retry === 'close')
    assert.equal(fs.readFileSync(unrelated, 'utf8'), 'Independent copy')
    fs.unlinkSync(unrelated)
    assert.equal(fs.existsSync(path.join(folder, copy)), false)
    assert.ok(fs.existsSync(dest))
    if (retry === 'close') assert.equal(workshop('reopen').url, first.url)
  }
  for (const name of ['state.json', 'site/snapshot.json']) {
    const dest = path.join(dir, name)
    const original = fs.readFileSync(dest)
    const before = workshop('status')
    fs.mkdirSync(dest + '.rollback-blocked')
    try {
      const failed = spawnSync(process.execPath, ['--import', denied, '--import', fault, launcher, 'open', dir],
        { encoding: 'utf8', timeout: 20000 })
      assert.equal(failed.status, 1, failed.stderr)
      assert.match(failed.stderr, /review changed.*retry/i)
      assert.equal(fs.readFileSync(dest + '.attempts', 'utf8'), 'install restore ')
      assert.equal(fs.existsSync(dest), false)
      const copy = fs.readdirSync(path.dirname(dest)).find(entry => entry.startsWith(path.basename(dest) + '.displaced-'))
      assert.deepEqual(fs.readFileSync(path.join(path.dirname(dest), copy)), original)
      assert.equal(workshop('status').url, before.url)
      assert.equal(fs.existsSync(dest), false)
    } finally {
      fs.rmdirSync(dest + '.rollback-blocked')
    }
    assert.equal(workshop('reopen').url, before.url)
    assertPublishedSequence(JSON.parse(fs.readFileSync(dir + '/state.json')).sequence)
  }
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
  checkPortableReplacement(dir)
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
  const interruptedSnapshot = blocked('open')
  assert.equal(interruptedSnapshot.status, 1, interruptedSnapshot.stderr)
  assert.match(interruptedSnapshot.stderr, /snapshot is busy/i)
  const stagedSnapshot = fs.readdirSync(dir).find(entry => entry.startsWith('resume-'))
  const snapshotFile = path.join(dir, 'site', 'snapshot.json')
  const liveSnapshot = fs.readFileSync(snapshotFile)
  const reference = path.join(dir, stagedSnapshot, 'expected', 'site', 'snapshot.json')
  const proposed = path.join(dir, stagedSnapshot, 'new', 'site', 'snapshot.json')
  const preparedSnapshot = fs.readFileSync(proposed)
  assert.deepEqual(fs.readFileSync(reference), preparedSnapshot)
  fs.writeFileSync(reference, 'Independent edit')
  for (const command of ['open', 'reopen', 'close']) {
    assert.throws(() => workshop(command), /review changed.*snapshot[.]json/i)
    assert.deepEqual(fs.readFileSync(snapshotFile), liveSnapshot)
    assert.equal(fs.readFileSync(reference, 'utf8'), 'Independent edit')
    assert.deepEqual(fs.readFileSync(proposed), preparedSnapshot)
  }
  fs.writeFileSync(reference, preparedSnapshot)
  fs.writeFileSync(snapshotFile, fs.readFileSync(path.join(dir, stagedSnapshot, 'new', 'site', 'snapshot.json')))
  assert.equal(workshop('open').url, first.url)
  assert.equal(fs.existsSync(path.join(dir, stagedSnapshot)), false)
  assertPublishedSequence(JSON.parse(fs.readFileSync(dir + '/state.json')).sequence)
  const afterSwitch = preload('after-switch.mjs', `
    import fs from 'node:fs'
    import path from 'node:path'
    for (const method of ['renameSync', 'linkSync']) {
      const install = fs[method]
      fs[method] = (from, to) => {
        install(from, to)
        if (path.basename(from) === 'publish') process.exit(17)
      }
    }
  `)
  for (const flags of [[], ['--import', denied]]) {
    for (const changed of ['old', 'original']) {
      const interrupted = spawnSync(process.execPath, [...flags, '--import', afterSwitch, launcher, 'open', dir], {
        encoding: 'utf8', timeout: 20000,
      })
      assert.equal(interrupted.status, 17, interrupted.stderr)
      const staging = path.join(dir, fs.readdirSync(dir).find(entry => entry.startsWith('resume-')))
      const copies = new Map()
      for (const name of ['brief.md', 'site/snapshot.json', 'site/app.js']) {
        fs.unlinkSync(path.join(dir, name))
        fs.appendFileSync(path.join(staging, changed, name), 'Independent edit')
        for (const version of ['old', 'original']) {
          const copy = path.join(staging, version, name)
          copies.set(fs.statSync(copy, { bigint: true }).ino, fs.readFileSync(copy))
        }
      }
      assert.equal(workshop('open').url, first.url)
      for (const entry of fs.readdirSync(dir)) {
        if (!entry.includes('.displaced-')) continue
        const copy = path.join(dir, entry)
        const { ino } = fs.lstatSync(copy, { bigint: true })
        if (!copies.has(ino)) continue
        assert.deepEqual(fs.readFileSync(copy), copies.get(ino))
        copies.delete(ino)
      }
      assert.equal(copies.size, 0)
    }
  }
  const changeReference = preload('change-reference.mjs', `
    import fs from 'node:fs'
    import path from 'node:path'
    const rename = fs.renameSync
    fs.renameSync = (from, to) => {
      if (path.basename(from) !== 'publish') return rename(from, to)
      const rollback = process.env.VERSION === 'old'
      if (!rollback) rename(from, to)
      const staging = path.dirname(to)
      const name = process.env.OUTPUT
      fs.unlinkSync(path.join(path.dirname(staging), name))
      fs.appendFileSync(path.join(staging, rollback ? 'original' : 'expected', name), ' ')
      if (process.env.INTERRUPT === 'yes') process.exit(17)
      if (rollback) throw Error('Publication interrupted')
    }
  `)
  for (const version of ['new', 'old']) for (const interrupt of ['yes', 'no']) {
    for (const name of ['brief.md', 'site/snapshot.json', 'site/app.js']) {
      const result = spawnSync(process.execPath, ['--import', changeReference, launcher, 'open', dir], {
        env: { ...env, OUTPUT: name, INTERRUPT: interrupt, VERSION: version }, encoding: 'utf8', timeout: 20000,
      })
      assert.equal(result.status, interrupt === 'yes' ? 17 : 1, result.stderr)
      if (interrupt === 'no') assert.match(result.stderr, /review changed/i)
      const staging = path.join(dir, fs.readdirSync(dir).find(entry => entry.startsWith('resume-')))
      const retained = path.join(staging, version, name)
      const reference = path.join(staging, version === 'old' ? 'original' : 'expected', name)
      const bytes = fs.readFileSync(retained)
      const saved = fs.readFileSync(dir + '/state.json')
      for (const command of ['open', 'reopen', 'close']) {
        assert.throws(() => workshop(command), /review changed/i)
        assert.equal(fs.lstatSync(path.join(dir, name), { throwIfNoEntry: false }), undefined)
        assert.ok(fs.lstatSync(dir + '/state.json').isSymbolicLink())
        assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
        assert.deepEqual(fs.readFileSync(retained), bytes)
        assert.deepEqual(fs.readFileSync(reference), Buffer.concat([bytes, Buffer.from(' ')]))
      }
      fs.writeFileSync(reference, bytes)
      assert.equal(workshop('open').url, first.url)
      assert.equal(fs.existsSync(staging), false)
    }
  }
  {
    const interrupted = spawnSync(process.execPath, ['--import', denied, '--import', afterSwitch, launcher, 'open', dir], {
      encoding: 'utf8', timeout: 20000,
    })
    assert.equal(interrupted.status, 17, interrupted.stderr)
    const staging = path.join(dir, fs.readdirSync(dir).find(entry => entry.startsWith('resume-')))
    for (const name of ['publish', 'current']) checkReplacement(staging, name)
    assert.equal(workshop('open').url, first.url)
  }
  for (const [flags, name] of [[[], 'brief.md'], [['--import', denied], 'state.json']]) {
    const dest = path.join(dir, name)
    const before = fs.readFileSync(dest)
    const writer = fs.openSync(dest, 'a')
    try {
      const interrupted = spawnSync(process.execPath, [...flags, '--import', afterSwitch, launcher, 'open', dir], {
        encoding: 'utf8', timeout: 20000,
      })
      assert.equal(interrupted.status, 17, interrupted.stderr)
      fs.writeSync(writer, 'Independent edit')
      const edited = Buffer.concat([before, Buffer.from('Independent edit')])
      const current = fs.readFileSync(dest)
      const staging = path.join(dir, fs.readdirSync(dir).find(entry => entry.startsWith('resume-')))
      for (const command of ['open', 'reopen', 'close']) {
        assert.throws(() => workshop(command), /review changed.*retry/i)
        assert.deepEqual(fs.readFileSync(dest), current)
        assert.deepEqual(fs.readFileSync(path.join(staging, 'old', name)), edited)
        assert.deepEqual(fs.readFileSync(path.join(staging, 'original', name)), before)
      }
      if (name === 'brief.md') fs.unlinkSync(dest)
      else fs.ftruncateSync(writer, before.length)
      assert.equal(workshop('open').url, first.url)
      if (name === 'brief.md') {
        const { ino } = fs.fstatSync(writer)
        const edit = fs.readdirSync(dir).find(entry => fs.lstatSync(path.join(dir, entry)).ino === ino)
        assert.ok(edit)
        assert.deepEqual(fs.readFileSync(path.join(dir, edit)), edited)
      }
    } finally {
      fs.closeSync(writer)
    }
  }
  const lateEdit = preload('late-edit.mjs', `
    import fs from 'node:fs'
    import path from 'node:path'
    const rename = fs.renameSync
    fs.renameSync = (from, to) => {
      rename(from, to)
      if (path.basename(to).startsWith('.cleanup-')) fs.writeSync(3, 'Late edit')
    }
  `)
  for (const [flags, name] of [[[], 'brief.md'], [[], 'site/index.html'], [['--import', denied], 'state.json']]) {
    const dest = path.join(dir, name)
    const before = fs.readFileSync(dest)
    const writer = fs.openSync(dest, 'a')
    try {
      const result = spawnSync(process.execPath, [...flags, '--import', lateEdit, launcher, 'open', dir], {
        encoding: 'utf8', timeout: 20000, stdio: ['ignore', 'pipe', 'pipe', writer],
      })
      assert.equal(result.status, 1, result.stderr)
      assert.match(result.stderr, /review changed/i)
      const cleanup = path.join(dir, fs.readdirSync(dir).find(entry => entry.startsWith('.cleanup-')))
      assert.deepEqual(fs.readFileSync(path.join(cleanup, 'old', name)), Buffer.concat([before, Buffer.from('Late edit')]))
      assert.deepEqual(fs.readFileSync(path.join(cleanup, 'original', name)), before)
      assert.throws(() => workshop('open'), /review changed/i)
      fs.ftruncateSync(writer, before.length)
      assert.equal(workshop('open').url, first.url)
      assert.equal(fs.existsSync(cleanup), false)
    } finally {
      fs.closeSync(writer)
    }
  }
  const detached = preload('detached-writer.mjs', `
    import fs from 'node:fs'
    import path from 'node:path'
    const rename = fs.renameSync
    fs.renameSync = (from, to) => {
      rename(from, to)
      if (!path.basename(to).startsWith('.cleanup-')) return
      const dest = process.env.OUTPUT
      const writer = fs.openSync(dest, 'a')
      try {
        fs.copyFileSync(dest, dest + '.replacement', fs.constants.COPYFILE_EXCL)
        rename(dest + '.replacement', dest)
        fs.writeSync(writer, 'Detached edit')
      } finally {
        fs.closeSync(writer)
      }
    }
  `)
  for (const [flags, name] of [[[], 'brief.md'], [[], 'site/index.html'], [['--import', denied], 'state.json']]) {
    const dest = path.join(dir, name)
    const result = spawnSync(process.execPath, [...flags, '--import', detached, launcher, 'open', dir], {
      env: { ...process.env, OUTPUT: dest }, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(result.status, 1, result.stderr)
    assert.match(result.stderr, /review changed/i)
    const cleanup = path.join(dir, fs.readdirSync(dir).find(entry => entry.startsWith('.cleanup-')))
    const proposed = path.join(cleanup, 'new', name)
    const published = fs.readFileSync(dest)
    for (const command of ['open', 'reopen', 'close']) {
      assert.throws(() => workshop(command), /review changed/i)
      assert.deepEqual(fs.readFileSync(dest), published)
      assert.deepEqual(fs.readFileSync(path.join(cleanup, 'expected', name)), published)
      assert.deepEqual(fs.readFileSync(proposed), Buffer.concat([published, Buffer.from('Detached edit')]))
    }
    fs.truncateSync(proposed, published.length)
    assert.equal(workshop('open').url, first.url)
    assert.equal(fs.existsSync(cleanup), false)
  }
  {
    const dest = path.join(dir, 'site', 'snapshot.json')
    const interrupted = spawnSync(process.execPath, ['--import', denied, launcher, 'open', dir], {
      env: { ...process.env, INTERRUPT_AFTER: 'snapshot.json' }, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(interrupted.status, 17, interrupted.stderr)
    const published = fs.readFileSync(dest)
    const writer = fs.openSync(dest, 'a')
    try {
      fs.copyFileSync(dest, dest + '.replacement', fs.constants.COPYFILE_EXCL)
      fs.renameSync(dest + '.replacement', dest)
      fs.writeSync(writer, 'Detached edit')
      for (const command of ['open', 'reopen', 'close']) {
        assert.throws(() => workshop(command), /review changed.*snapshot\.json/i)
        const retained = path.join(dir, fs.readdirSync(dir).find(entry => entry.startsWith('.cleanup-')))
        assert.deepEqual(fs.readFileSync(dest), published)
        assert.deepEqual(fs.readFileSync(path.join(retained, 'expected', 'site', 'snapshot.json')), published)
        assert.deepEqual(fs.readFileSync(path.join(retained, 'snapshot.json')), Buffer.concat([published, Buffer.from('Detached edit')]))
      }
      fs.ftruncateSync(writer, published.length)
    } finally {
      fs.closeSync(writer)
    }
    assert.equal(workshop('open').url, first.url)
  }
  const partialCleanup = preload('partial-cleanup.mjs', `
    import fs from 'node:fs'
    import path from 'node:path'
    const remove = fs.rmSync
    fs.rmSync = (folder, options) => {
      if (path.basename(folder) === 'current' && path.basename(path.dirname(folder)).startsWith('.cleanup-')) {
        remove(folder, options)
        process.exit(17)
      }
      const marker = path.join(folder, 'current')
      if (options?.recursive && fs.existsSync(marker)) {
        fs.unlinkSync(marker)
        process.exit(17)
      }
      remove(folder, options)
    }
  `)
  for (const flags of [[], ['--import', denied]]) {
    const interrupted = spawnSync(process.execPath, [...flags, '--import', partialCleanup, launcher, 'open', dir], {
      encoding: 'utf8', timeout: 20000,
    })
    assert.equal(interrupted.status, 17, interrupted.stderr)
    assertPublishedSequence(JSON.parse(fs.readFileSync(dir + '/state.json')).sequence)
    const completed = fs.readdirSync(dir).filter(entry => entry.startsWith('.cleanup-'))
    assert.equal(completed.length, 1)
    const owned = path.join(dir, completed[0])
    const copy = path.join(dir, '.cleanup-' + randomUUID())
    fs.cpSync(owned, copy, { recursive: true, verbatimSymlinks: true })
    fs.writeFileSync(path.join(copy, 'independent'), 'Keep')
    const copies = recoveryCopies(owned)
    if (!flags.length) for (const name of ['old/site', 'new/site']) checkReplacement(owned, name)
    const independent = path.join(owned, 'independent')
    fs.writeFileSync(independent, 'Recovery copy')
    assert.throws(() => workshop('reopen'), /review changed.*independent/i)
    assert.equal(fs.readFileSync(independent, 'utf8'), 'Recovery copy')
    assert.deepEqual(recoveryCopies(owned), copies)
    assert.ok(fs.existsSync(path.join(owned, 'preparing')))
    fs.unlinkSync(independent)
    assert.equal(workshop('open').url, first.url)
    assert.equal(fs.existsSync(owned), false)
    assert.equal(fs.readFileSync(path.join(copy, 'independent'), 'utf8'), 'Keep')
    fs.rmSync(copy, { recursive: true })
    assert.equal(workshop('reopen').key, first.key)
  }
  const lastMarker = preload('last-marker.mjs', `
    import fs from 'node:fs'
    import path from 'node:path'
    const unlink = fs.unlinkSync
    fs.unlinkSync = file => {
      if (path.basename(file) === 'preparing' && path.basename(path.dirname(file)).startsWith('.cleanup-'))
        process.exit(17)
      unlink(file)
    }
  `)
  for (const flags of [[], ['--import', denied]]) {
    const interrupted = spawnSync(process.execPath, [...flags, '--import', lastMarker, launcher, 'open', dir], {
      encoding: 'utf8', timeout: 20000,
    })
    assert.equal(interrupted.status, 17, interrupted.stderr)
    const owned = path.join(dir, fs.readdirSync(dir).find(entry => entry.startsWith('.cleanup-')))
    assert.deepEqual(fs.readdirSync(owned), ['preparing'])
    assert.equal(workshop('open').url, first.url)
    assert.equal(fs.existsSync(owned), false)
  }
  const replaceDirectory = preload('replace-directory.mjs', `
    import fs from 'node:fs'
    import path from 'node:path'
    const { renameSync, linkSync } = fs
    const { STEP, HELD, TREE } = process.env
    let target
    function replace() {
      renameSync(target, HELD)
      fs.cpSync(HELD, target, { recursive: true, verbatimSymlinks: true })
      fs.writeFileSync(path.join(target, 'independent'), 'Independent site')
    }
    fs.renameSync = (from, to) => {
      if (path.basename(from) !== 'publish') return renameSync(from, to)
      const staging = path.dirname(from)
      target = TREE === 'staging' ? staging : path.join(path.dirname(staging), 'site', path.basename(staging))
      if (STEP !== 'old') renameSync(from, to)
      if (STEP !== 'cleanup') {
        replace()
        process.exit(17)
      }
    }
    fs.linkSync = (from, to) => {
      linkSync(from, to)
      if (target && to === ${JSON.stringify(file)}) replace()
    }
  `)
  for (const tree of ['site', 'staging']) for (const step of ['old', 'new', 'cleanup']) {
    const held = path.join(temp, 'held-site')
    const result = spawnSync(process.execPath, ['--import', replaceDirectory, launcher, 'open', dir], {
      env: { ...env, STEP: step, HELD: held, TREE: tree }, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(result.status, step === 'cleanup' ? 1 : 17, result.stderr)
    if (step === 'cleanup') assert.match(result.stderr, /review changed.*retry/i)
    const name = fs.readdirSync(dir + '/site').find(entry => entry.startsWith('resume-'))
    const assets = path.join(dir, 'site', name)
    const staging = path.join(dir, name)
    const target = tree === 'staging' ? staging : assets
    const saved = fs.readFileSync(dir + '/state.json')
    const copies = ['original', 'expected'].map(version => path.join(staging, version, 'site', 'snapshot.json'))
    const bytes = copies.map(copy => fs.readFileSync(copy))
    fs.writeFileSync(listenerFile, JSON.stringify(live))
    try {
      for (const cmd of ['open', 'reopen', 'close']) {
        const conflict = spawnSync(process.execPath, [launcher, cmd, dir], { encoding: 'utf8', timeout: 20000 })
        assert.equal(conflict.status, 1, conflict.stderr)
        assert.match(conflict.stderr, /review changed.*retry/i)
        assert.equal(fs.readFileSync(target + '/independent', 'utf8'), 'Independent site')
        assert.deepEqual(copies.map(copy => fs.readFileSync(copy)), bytes)
        assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
        assert.deepEqual(workshop('status').listener, live)
        if (step !== 'cleanup') assert.ok(fs.lstatSync(file).isSymbolicLink())
      }
      fs.renameSync(target, held + '-independent-' + tree + '-' + step)
      fs.renameSync(held, target)
      fs.utimesSync(listenerFile, new Date(), new Date())
      const resumed = workshop('open', ...route)
      assert.equal(resumed.url, first.url)
      assert.deepEqual(resumed.listener, live)
      assert.equal(fs.existsSync(staging), false)
      assert.equal(fs.existsSync(assets), false)
      assertPublishedSequence(JSON.parse(saved).sequence)
    } finally {
      fs.unlinkSync(listenerFile)
    }
  }
  for (const [name, missing, linked] of [
    ['state.json', false], ['snapshot.json', false], ['state.json', true], ['snapshot.json', true],
    ['state.json', true, true], ['state.json', false, true],
  ]) {
    const before = JSON.parse(fs.readFileSync(dir + '/state.json'))
    fs.writeFileSync(listenerFile, JSON.stringify(live))
    try {
      fs.unlinkSync(file)
      const interrupted = spawnSync(process.execPath, ['--import', linked ? afterSwitch : denied, launcher, 'open', dir, ...route], {
        env: { ...env, INTERRUPT_AFTER: name }, encoding: 'utf8', timeout: 20000,
      })
      assert.equal(interrupted.status, 17, interrupted.stderr)
      const saved = fs.readFileSync(dir + '/state.json')
      const committed = JSON.parse(saved)
      assert.ok(committed.sequence > before.sequence)
      assert.deepEqual(workshop('status').listener, live)
      const snapshot = dir + '/site/snapshot.json'
      if (missing || linked) fs.unlinkSync(snapshot)
      if (linked && !missing) {
        fs.writeFileSync(snapshot, 'Independent replacement')
        const conflict = spawnSync(process.execPath, [launcher, 'reopen', dir], { encoding: 'utf8', timeout: 20000 })
        assert.equal(conflict.status, 1, conflict.stderr)
        assert.match(conflict.stderr, /retry.*review changed/i)
        assert.equal(fs.readFileSync(snapshot, 'utf8'), 'Independent replacement')
        assert.deepEqual(workshop('status').listener, live)
        fs.unlinkSync(snapshot)
      }
      fs.utimesSync(listenerFile, new Date(), new Date())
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
  const editDuringStartup = preload('edit-during-startup.mjs', `
    import children from 'node:child_process'
    import fs from 'node:fs'
    import { syncBuiltinESMExports } from 'node:module'
    const exec = children.execFileSync
    children.execFileSync = (...args) => {
      const result = exec(...args)
      const file = process.env.EDIT_FILE
      if (process.env.OUTPUT) {
        fs.writeFileSync(file, 'Independent output')
      } else if (process.env.REPLACE) {
        fs.copyFileSync(file, file + '.replacement')
        fs.renameSync(file + '.replacement', file)
      } else {
        const state = JSON.parse(fs.readFileSync(file))
        state.brief = 'Independent draft'
        fs.writeFileSync(file, JSON.stringify(state))
      }
      return result
    }
    syncBuiltinESMExports()
  `)
  for (const flags of [[], ['--import', denied]]) {
    for (const cmd of ['open', 'reopen']) {
      const dest = dir + '/state.json'
      const saved = fs.readFileSync(dest)
      const replace = cmd === 'reopen'
      const failed = spawnSync(process.execPath, [...flags, '--import', editDuringStartup, launcher, cmd, dir], {
        env: { ...env, EDIT_FILE: dest, REPLACE: replace ? '1' : '' }, encoding: 'utf8', timeout: 20000,
      })
      assert.equal(failed.status, 1, failed.stderr)
      assert.match(failed.stderr, /review changed.*retry/i)
      const expected = replace ? saved : Buffer.from(JSON.stringify({ ...JSON.parse(saved), brief: 'Independent draft' }))
      assert.deepEqual(fs.readFileSync(dest), expected)
      assert.ok(fs.readdirSync(dir).some(name => name.startsWith('resume-')))
      const staging = path.join(dir, fs.readdirSync(dir).find(name => name.startsWith('resume-')))
      if (replace) fs.appendFileSync(dest, ' ')
      checkConflictCopies(dir, staging, dest, saved)
      fs.writeFileSync(dest, saved)
      assert.equal(workshop(cmd).url, first.url)
      for (const folder of folders) assert.ok(!fs.readdirSync(folder).some(name => name.startsWith('resume-')))
    }
  }
  const outputs = ['brief.md', 'current.json', 'handoff.md', 'site/walkthrough.html', 'site/snapshot.json',
    'site/index.html', 'proposal.md', 'poteto.md']
  for (const flags of [[], ['--import', denied]]) {
    for (const name of [...outputs, 'site/app.js', 'site/mermaid.min.js', 'site/NOTICE.txt']) {
      const dest = dir + '/' + name
      const cmd = name.startsWith('site/') ? 'reopen' : 'open'
      if (name === 'poteto.md') {
        const state = JSON.parse(fs.readFileSync(dir + '/state.json'))
        fs.writeFileSync(dir + '/state.json', JSON.stringify({ ...state, returnKey: randomUUID() }))
      }
      if (name === 'proposal.md' || name === 'poteto.md') fs.writeFileSync(dest, 'Earlier revision')
      const previous = fs.readFileSync(dest)
      const saved = fs.readFileSync(dir + '/state.json')
      if (cmd === 'open') fs.unlinkSync(file)
      const failed = spawnSync(process.execPath, [...flags, '--import', editDuringStartup, launcher, cmd, dir], {
        env: { ...env, EDIT_FILE: dest, OUTPUT: '1' }, encoding: 'utf8', timeout: 20000,
      })
      assert.equal(failed.status, 1, failed.stderr)
      assert.match(failed.stderr, /review changed.*retry/i)
      assert.equal(fs.readFileSync(dest, 'utf8'), 'Independent output')
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
      assert.ok(fs.readdirSync(dir).some(entry => entry.startsWith('resume-')))
      fs.writeFileSync(dest, previous)
      assert.equal(workshop(cmd).url, first.url)
      for (const folder of folders) assert.ok(!fs.readdirSync(folder).some(entry => entry.startsWith('resume-')))
    }
  }
  const editDuringConfirmation = preload('edit-during-confirmation.mjs', `
    import fs from 'node:fs'
    const json = Response.prototype.json
    Response.prototype.json = async function () {
      const body = await json.call(this)
      if (typeof body?.active === 'boolean') fs.appendFileSync(process.env.EDIT_FILE, ' ')
      return body
    }
  `)
  for (const flags of [[], ['--import', denied]]) {
    for (const name of ['state.json', 'site/snapshot.json', 'site/app.js']) {
      const dest = dir + '/' + name
      const previous = fs.readFileSync(dest)
      const saved = fs.readFileSync(dir + '/state.json')
      const failed = spawnSync(process.execPath, [...flags, '--import', editDuringConfirmation, launcher, 'open', dir], {
        env: { ...env, EDIT_FILE: dest }, encoding: 'utf8', timeout: 20000,
      })
      assert.equal(failed.status, 1, failed.stderr)
      assert.match(failed.stderr, /review changed.*retry/i)
      assert.equal(fs.readFileSync(dest, 'utf8'), previous.toString() + ' ')
      assert.ok(fs.readdirSync(dir).some(name => name.startsWith('resume-')))
      fs.writeFileSync(dest, previous)
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
      assert.equal(workshop('open').url, first.url)
      for (const folder of folders) assert.ok(!fs.readdirSync(folder).some(name => name.startsWith('resume-')))
    }
  }
  const priorReview = fs.readFileSync(dir + '/state.json')
  const priorPage = fs.readFileSync(file)
  const priorSnapshot = fs.readFileSync(dir + '/site/snapshot.json')
  function restorePriorSite() {
    fs.writeFileSync(file, priorPage)
    fs.writeFileSync(dir + '/site/snapshot.json', priorSnapshot)
  }
  async function recoverOutputs(optional, flags, editInPlace) {
    restorePriorSite()
    const state = JSON.parse(priorReview)
    if (optional === 'poteto.md') {
      state.returnKey = state.key
      state.returnDigest = createHash('sha256').update(fs.readFileSync(dir + '/brief.md')).digest('hex')
    } else state.draft = state.base
    fs.writeFileSync(dir + '/state.json', JSON.stringify(state))
    workshop('open')
    const outputs = ['brief.md', 'poteto.md', 'current.json', 'handoff.md', 'proposal.md', 'site/walkthrough.html']
      .filter(name => name === optional || !['poteto.md', 'proposal.md'].includes(name))
    const expected = outputs.map(name => [name, fs.readFileSync(dir + '/' + name)])
    for (const name of outputs) fs.writeFileSync(dir + '/' + name, 'Earlier revision')
    fs.writeFileSync(listenerFile, JSON.stringify(live))
    fs.utimesSync(listenerFile, 1, 1)
    try {
      const interrupted = spawnSync(process.execPath, [...flags, launcher, 'open', dir, ...route], {
        env: { ...env, INTERRUPT_AFTER: optional === 'poteto.md' ? 'state.json' : 'snapshot.json' },
        encoding: 'utf8', timeout: 20000,
      })
      assert.equal(interrupted.status, 17, interrupted.stderr)
      const saved = fs.readFileSync(dir + '/state.json')
      const names = [...outputs, 'site/snapshot.json', 'site/index.html']
      if (editInPlace) {
        for (const name of names) {
          const dest = dir + '/' + name
          const inode = fs.statSync(dest).ino
          fs.writeFileSync(dest, 'Edited in place')
          assert.equal(fs.statSync(dest).ino, inode)
        }
      }
      for (const name of names) {
        const dest = dir + '/' + name
        if (editInPlace) {
          const refused = spawnSync(process.execPath, [launcher, 'open', dir], { encoding: 'utf8', timeout: 20000 })
          assert.equal(refused.status, 1, refused.stderr)
          assert.match(refused.stderr, /retry.*review changed/i)
          assert.equal(fs.readFileSync(dest, 'utf8'), 'Edited in place')
          assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
          assert.deepEqual(workshop('status').listener, live)
        }
        fs.unlinkSync(dest)
        fs.writeFileSync(dest, 'Unrelated edit')
        const conflict = spawnSync(process.execPath, [launcher, 'reopen', dir], { encoding: 'utf8', timeout: 20000 })
        assert.equal(conflict.status, 1, conflict.stderr)
        assert.match(conflict.stderr, /retry.*review changed/i)
        assert.equal(fs.readFileSync(dest, 'utf8'), 'Unrelated edit')
        assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
        fs.unlinkSync(dest)
      }
      fs.unlinkSync(dir + '/site/snapshot.json')
      fs.utimesSync(listenerFile, new Date(), new Date())
      const resumed = workshop('reopen', ...route)
      assert.equal(resumed.url, first.url)
      assert.deepEqual(resumed.listener, live)
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
      for (const [name, bytes] of expected) assert.deepEqual(fs.readFileSync(dir + '/' + name), bytes)
      assertPublishedSequence(JSON.parse(saved).sequence)
      await checkServed(JSON.parse(saved).sequence)
      for (const folder of folders) assert.ok(!fs.readdirSync(folder).some(name => name.startsWith('resume-')))
    } finally {
      fs.unlinkSync(listenerFile)
    }
    restorePriorSite()
    fs.writeFileSync(dir + '/state.json', priorReview)
    fs.unlinkSync(dir + '/' + optional)
    workshop('open')
  }
  for (const optional of ['poteto.md', 'proposal.md']) {
    await recoverOutputs(optional, ['--import', denied], false)
    await recoverOutputs(optional, ['--import', denied, '--import', afterSwitch], true)
    await recoverOutputs(optional, ['--import', afterSwitch], true)
  }
  for (const flags of [[], ['--import', denied]]) {
    restorePriorSite()
    const state = JSON.parse(priorReview)
    state.returnKey = randomUUID()
    fs.writeFileSync(dir + '/state.json', JSON.stringify(state))
    const obsolete = [dir + '/poteto.md', dir + '/proposal.md']
    for (const dest of obsolete) fs.writeFileSync(dest, 'Earlier revision')
    const interrupted = spawnSync(process.execPath, [...flags, '--import', afterSwitch, launcher, 'open', dir], {
      encoding: 'utf8', timeout: 20000,
    })
    assert.equal(interrupted.status, 17, interrupted.stderr)
    for (const dest of obsolete) fs.writeFileSync(dest, 'Keep this edit')
    for (const dest of obsolete) {
      const refused = spawnSync(process.execPath, [launcher, 'reopen', dir], { encoding: 'utf8', timeout: 20000 })
      assert.equal(refused.status, 1, refused.stderr)
      assert.match(refused.stderr, /retry.*review changed/i)
      assert.equal(fs.readFileSync(dest, 'utf8'), 'Keep this edit')
      fs.unlinkSync(dest)
    }
    assert.equal(workshop('open').url, first.url)
    for (const dest of obsolete) assert.equal(fs.existsSync(dest), false)
    for (const folder of folders) assert.ok(!fs.readdirSync(folder).some(name => name.startsWith('resume-')))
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
  function startWaitingListener() {
    return JSON.parse(execFileSync(process.execPath, ['--import', denied, '--import', blockedListener, launcher, 'open', dir, ...route], {
      env, timeout: 20000,
    }))
  }
  const beforeSite = preload('before-site.mjs', `
    import fs from 'node:fs'
    const copy = fs.cpSync
    fs.cpSync = (from, to, options) => {
      if (to === ${JSON.stringify(dir + '/site')}) process.exit(17)
      return copy(from, to, options)
    }
  `)
  const disconnect = preload('disconnect.mjs', `
    import children from 'node:child_process'
    import http from 'node:http'
    import { syncBuiltinESMExports } from 'node:module'
    const exec = children.execFileSync
    children.execFileSync = (node, args, options) => {
      const stop = () => exec(node, [args[0], 'stop', '--port', options.env.LAVISH_AXI_PORT], options)
      if (!process.env.LATE_DISCONNECT) {
        stop()
        throw Object.assign(Error('Disconnected'), { status: 74 })
      }
      const result = exec(node, args, options)
      const request = http.request
      http.request = (url, ...rest) => {
        if (String(url).endsWith('/listener')) stop()
        return request(url, ...rest)
      }
      syncBuiltinESMExports()
      return result
    }
    syncBuiltinESMExports()
  `)
  for (const cmd of ['open', 'reopen']) {
    const state = JSON.parse(fs.readFileSync(dir + '/state.json'))
    fs.writeFileSync(dir + '/state.json', JSON.stringify({ ...state, returnKey: randomUUID() }))
    const saved = fs.readFileSync(dir + '/state.json')
    fs.unlinkSync(file)
    const surviving = outputs.filter(name => name !== 'site/index.html')
    for (const name of surviving) fs.writeFileSync(dir + '/' + name, 'Keep ' + name)
    const failed = spawnSync(process.execPath, ['--import', disconnect, launcher, cmd, dir], {
      encoding: 'utf8', timeout: 20000,
    })
    assert.equal(failed.status, 1, failed.stderr)
    assert.match(failed.stderr, /editor disconnected.*retry/i)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
    assert.ok(fs.statSync(file).isFile())
    for (const name of surviving) assert.equal(fs.readFileSync(dir + '/' + name, 'utf8'), 'Keep ' + name)
    assert.equal(workshop(cmd).url, first.url)
    for (const name of ['proposal.md', 'poteto.md']) assert.equal(fs.existsSync(dir + '/' + name), false)
  }
  const retryInterruption = preload('retry-interruption.mjs', `
    import children from 'node:child_process'
    import fs from 'node:fs'
    import { syncBuiltinESMExports } from 'node:module'
    const remove = fs.rmSync
    fs.rmSync = (folder, options) => {
      remove(folder, options)
      if (options?.recursive && folder === process.env.WAITING_GUARD) process.exit(17)
    }
    const rmdir = fs.rmdirSync
    fs.rmdirSync = folder => {
      rmdir(folder)
      if (folder === process.env.WAITING_GUARD) process.exit(17)
    }
    children.execFileSync = () => process.exit(17)
    syncBuiltinESMExports()
  `)
  async function failedStartup(cmd, late, portable) {
    const { listener } = startWaitingListener()
    for (let n = 0; n < 60 && fs.existsSync(file); n++) await delay(50)
    assert.equal(fs.existsSync(file), false)
    const before = fs.readFileSync(dir + '/state.json')
    const flags = portable ? ['--import', denied] : []
    if (late) {
      fs.rmSync(dir + '/site', { recursive: true })
      const interrupted = spawnSync(process.execPath, [...flags, '--import', beforeSite, launcher, cmd, dir], {
        encoding: 'utf8', timeout: 20000,
      })
      assert.equal(interrupted.status, 17, interrupted.stderr)
      assert.equal(fs.existsSync(dir + '/site'), false)
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), before)
      assert.deepEqual(workshop('status').listener, listener)
    }
    const failed = spawnSync(process.execPath, [...flags, '--import', disconnect, launcher, cmd, dir], {
      env: { ...process.env, LATE_DISCONNECT: late ? '1' : '' }, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(failed.status, 1, failed.stderr)
    if (late) assert.match(failed.stderr, /could not confirm the review.*retry/i)
    else assert.match(failed.stderr, /editor disconnected.*retry/i)
    assertPublishedSequence(JSON.parse(before).sequence)
    const stale = temp + '/stale.json'
    const command = cmd === 'open' ? 'resolve' : 'ack'
    fs.writeFileSync(stale, JSON.stringify(command === 'resolve'
      ? { key: first.key, id: randomUUID(), finding: 'Earlier finding', evidence: ['Earlier review'] }
      : { key: first.key, digest: '0'.repeat(64), role: 'alignment', by: 'Alignment', readback: 'Earlier review' }))
    const refused = spawnSync(process.execPath, [launcher, command, dir, stale], { encoding: 'utf8', timeout: 20000 })
    assert.equal(refused.status, 1, refused.stderr)
    assert.match(refused.stderr, /open DIR.*retry/i)
    const guard = fs.readdirSync(dir).find(name => name.startsWith('resume-'))
    assert.ok(guard)
    const retry = spawnSync(process.execPath, ['--import', retryInterruption, launcher, cmd, dir], {
      env: { ...process.env, WAITING_GUARD: path.join(fs.realpathSync(dir), guard) }, encoding: 'utf8', timeout: 20000,
    })
    assert.equal(retry.status, 17, retry.stderr)
    const stamp = fs.statSync(listenerFile).mtimeMs
    for (let n = 0; n < 60 && fs.statSync(listenerFile).mtimeMs === stamp; n++) await delay(50)
    assert.ok(fs.statSync(listenerFile).mtimeMs > stamp)
    assert.deepEqual(workshop('status').listener, listener)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), before)
    fs.writeFileSync(dir + '/state.json', JSON.stringify({ ...JSON.parse(before), receipt: 'Review updated.' }))
    const resumed = workshop(cmd)
    assert.equal(resumed.url, first.url)
    assert.equal(resumed.key, first.key)
    assert.deepEqual(resumed.listener, listener)
    const recovered = JSON.parse(fs.readFileSync(dir + '/state.json'))
    assert.ok(recovered.sequence > JSON.parse(before).sequence)
    await checkServed(recovered.sequence)
    const renewed = fs.statSync(listenerFile).mtimeMs
    for (let n = 0; n < 60 && fs.statSync(listenerFile).mtimeMs === renewed; n++) await delay(50)
    assert.ok(fs.statSync(listenerFile).mtimeMs > renewed)
    assert.equal(JSON.parse(fs.readFileSync(dir + '/state.json')).receipt, 'Review updated.')
    assert.equal(workshop('pause').listener, null)
    assert.equal(workshop('next', '1').event, 'waiting')
    assert.equal(JSON.parse(fs.readFileSync(dir + '/state.json')).receipt, undefined)
  }
  for (const cmd of ['open', 'reopen']) {
    await failedStartup(cmd, false, false)
    await failedStartup(cmd, true, false)
    await failedStartup(cmd, true, true)
  }
  const partialWrite = preload('partial-write.mjs', `
    import fs from 'node:fs'
    import path from 'node:path'
    const open = fs.openSync
    const write = fs.writeSync
    let target
    fs.openSync = (name, flags, ...args) => {
      const fd = open(name, flags, ...args)
      if (flags === 'wx' && path.basename(name) === process.env.OUTPUT) target = fd
      return fd
    }
    fs.writeSync = (file, data, ...args) => {
      if (file === target) {
        write(file, process.env.BETWEEN ? data : Buffer.from(data).subarray(0, 7), ...args)
        process.exit(17)
      }
      return write(file, data, ...args)
    }
  `)
  const restoringListener = startWaitingListener().listener
  for (let n = 0; n < 60 && fs.existsSync(file); n++) await delay(50)
  assert.equal(fs.existsSync(file), false)
  const stateFile = dir + '/state.json'
  fs.writeFileSync(stateFile, JSON.stringify({ ...JSON.parse(fs.readFileSync(stateFile)), receipt: 'Review updated.' }))
  for (const cmd of ['open', 'reopen']) {
    const flags = cmd === 'open' ? [] : ['--import', denied]
    for (const name of ['app.js', 'mermaid.min.js', 'NOTICE.txt', 'references/' + path.basename(image),
      'walkthrough.html', 'snapshot.json', 'index.html']) {
      const dest = dir + '/site/' + name
      const before = fs.readFileSync(stateFile)
      const previous = ['index.html', 'snapshot.json'].includes(name) ? null : fs.readFileSync(dest)
      fs.rmSync(file, { force: true })
      fs.rmSync(dest, { force: true })
      const interrupted = spawnSync(process.execPath, [...flags, '--import', partialWrite, launcher, cmd, dir], {
        env: { ...env, OUTPUT: path.basename(name) }, encoding: 'utf8', timeout: 20000,
      })
      assert.equal(interrupted.status, 17, interrupted.stderr)
      assert.equal(fs.existsSync(dest), false, name)
      assert.equal(fs.existsSync(file), false)
      assert.deepEqual(fs.readFileSync(stateFile), before)
      assert.deepEqual(workshop('status').listener, restoringListener)
      const resumed = JSON.parse(execFileSync(process.execPath, [...flags, launcher, cmd, dir], { env, timeout: 20000 }))
      assert.deepEqual(resumed.listener, restoringListener)
      assert.equal(resumed.url, first.url)
      assert.equal(resumed.key, first.key)
      if (previous) assert.deepEqual(fs.readFileSync(dest), previous)
      const recovered = JSON.parse(fs.readFileSync(stateFile))
      assert.ok(recovered.sequence > JSON.parse(before).sequence)
      assertPublishedSequence(recovered.sequence)
      await checkServed(recovered.sequence)
      for (const folder of folders) assert.ok(!fs.readdirSync(folder).some(entry => entry.startsWith('resume-')))
    }
  }
  const editBeforeFallback = preload('edit-before-fallback.mjs', `
    import fs from 'node:fs'
    const read = fs.readFileSync
    let checked = false
    fs.readFileSync = (file, ...args) => {
      const bytes = read(file, ...args)
      if (typeof file === 'string' && file.endsWith('original-' + process.env.ASSET)) checked = true
      return bytes
    }
    const request = globalThis.fetch
    globalThis.fetch = async (...args) => {
      const response = await request(...args)
      if (checked && response.url.endsWith('/health')) {
        checked = false
        fs.writeFileSync(process.env.EDIT_FILE, 'Independent edit')
      }
      return response
    }
  `)
  const unreadable = preload('unreadable.mjs', `
    import fs from 'node:fs'
    import path from 'node:path'
    const read = fs.readFileSync
    fs.readFileSync = (file, ...args) => {
      if (typeof file === 'string' && path.resolve(file) === process.env.OUTPUT) throw Error('EACCES')
      return read(file, ...args)
    }
  `)
  const removeDuringConfirmation = preload('remove-during-confirmation.mjs', `
    import fs from 'node:fs'
    const json = Response.prototype.json
    let confirmations = 0
    Response.prototype.json = async function () {
      const body = await json.call(this)
      if (typeof body?.active === 'boolean' && ++confirmations === 2) fs.unlinkSync(process.env.OUTPUT)
      return body
    }
  `)
  const browser = await chromium.launch({ executablePath: process.env.CHROME })
  try {
    for (const cmd of ['open', 'reopen']) {
      const site = dir + '/site'
      const capture = 'references/' + path.basename(image)
      const assets = ['app.js', 'mermaid.min.js', 'NOTICE.txt', 'walkthrough.html', capture]
      const beforeCollision = fs.readFileSync(stateFile)
      await checkCollision(first.url, () => {
        checkLockFailure(new URL(first.url).port)
        const result = spawnSync(process.execPath, ['--import', unreadable, launcher, cmd, dir], {
          env: { ...env, OUTPUT: path.resolve(site, 'app.js') }, encoding: 'utf8', timeout: 20000,
        })
        return { error: { code: result.status }, stderr: result.stderr }
      })
      assert.deepEqual(fs.readFileSync(stateFile), beforeCollision)
      assert.deepEqual(workshop('status').listener, restoringListener)
      assert.equal(workshop(cmd).url, first.url)
      for (const name of ['app.js', 'mermaid.min.js', 'NOTICE.txt', 'walkthrough.html']) {
        const dest = site + '/' + name
        const prior = fs.readFileSync(stateFile)
        const expected = fs.readFileSync(dest)
        const previous = Buffer.from('Previous ' + name)
        fs.writeFileSync(dest, previous)
        fs.unlinkSync(file)
        const flags = cmd === 'open' ? [] : ['--import', denied]
        const failed = spawnSync(process.execPath, [...flags, '--import', editBeforeFallback, launcher, cmd, dir], {
          env: { ...env, ASSET: name, EDIT_FILE: dest }, encoding: 'utf8', timeout: 20000,
        })
        assert.equal(failed.status, 1, failed.stderr)
        assert.match(failed.stderr, /review changed.*retry/i)
        const guard = fs.readdirSync(dir).find(entry => entry.startsWith('resume-'))
        assert.ok(guard)
        const original = path.join(dir, guard, 'originals', 'original-' + name)
        const retry = spawnSync(process.execPath, [launcher, cmd, dir], { env, encoding: 'utf8', timeout: 20000 })
        assert.equal(retry.status, 1, retry.stderr)
        assert.match(retry.stderr, /review changed.*retry/i)
        assert.deepEqual(fs.readFileSync(original), previous)
        assert.equal(fs.readFileSync(dest, 'utf8'), 'Independent edit')
        assert.deepEqual(fs.readFileSync(stateFile), prior)
        assert.deepEqual(workshop('status').listener, restoringListener)
        const close = spawnSync(process.execPath, [launcher, 'close', dir], { env, encoding: 'utf8', timeout: 20000 })
        assert.equal(close.status, 1, close.stderr)
        assert.match(close.stderr, /review changed.*retry/i)
        assert.deepEqual(workshop('status').listener, restoringListener)
        assert.deepEqual(fs.readFileSync(original), previous)
        assert.equal(fs.readFileSync(dest, 'utf8'), 'Independent edit')
        assert.deepEqual(fs.readFileSync(stateFile), prior)
        assert.equal((await request(first.url)).status, 200)
        const backup = fs.statSync(original, { bigint: true })
        fs.writeFileSync(dest, previous)
        const upgraded = JSON.parse(execFileSync(process.execPath, [...flags, launcher, cmd, dir], { env, timeout: 20000 }))
        assert.equal(upgraded.url, first.url)
        assert.equal(upgraded.key, first.key)
        assert.deepEqual(upgraded.listener, restoringListener)
        assert.deepEqual(fs.readFileSync(dest), expected)
        assert.deepEqual(workshop(cmd), upgraded)
        assertPublishedSequence(JSON.parse(fs.readFileSync(stateFile)).sequence)
        assert.equal(fs.existsSync(original), false)
        const displaced = fs.readdirSync(dir).find(entry => entry.includes('.displaced-') && fs.lstatSync(path.join(dir, entry), { bigint: true }).ino === backup.ino)
        assert.ok(displaced)
        assert.deepEqual(fs.readFileSync(path.join(dir, displaced)), previous)
        for (const folder of ['draft', 'originals']) {
          fs.writeFileSync(dest, previous)
          const interrupted = spawnSync(process.execPath, ['--import', partialWrite, launcher, cmd, dir], {
            env: { ...env, OUTPUT: 'original-' + name }, encoding: 'utf8', timeout: 20000,
          })
          assert.equal(interrupted.status, 17, interrupted.stderr)
          const staging = path.join(dir, fs.readdirSync(dir).find(entry => entry.startsWith('resume-')))
          if (folder === 'originals') fs.renameSync(path.join(staging, 'draft'), path.join(staging, folder))
          const copy = path.join(staging, folder, 'original-' + name)
          assert.deepEqual(fs.readFileSync(copy), previous.subarray(0, 7))
          fs.unlinkSync(copy)
          const edit = Buffer.from('Independent ' + randomUUID())
          fs.writeFileSync(copy, edit)
          if (folder === 'originals') fs.writeFileSync(dest, expected)
          const { ino } = fs.statSync(copy, { bigint: true })
          assert.deepEqual(workshop(cmd).listener, restoringListener)
          assert.deepEqual(fs.readFileSync(dest), expected)
          const retained = fs.readdirSync(dir).find(entry => entry.includes('.displaced-') && fs.lstatSync(path.join(dir, entry), { bigint: true }).ino === ino)
          assert.ok(retained)
          assert.deepEqual(fs.readFileSync(path.join(dir, retained)), edit)
        }
      }
      for (const between of ['', '1']) {
        const saved = fs.readFileSync(stateFile)
        const expected = assets.map(name => fs.readFileSync(site + '/' + name))
        const older = expected[3].toString().replaceAll('PStack Workshop', 'Workshop')
        assert.notEqual(older, expected[3].toString())
        fs.writeFileSync(site + '/walkthrough.html', between ? older : older.slice(0, -20))
        fs.writeFileSync(site + '/app.js', '/* Previous release */')
        fs.writeFileSync(site + '/NOTICE.txt', '')
        fs.unlinkSync(site + '/mermaid.min.js')
        const interrupted = spawnSync(process.execPath, ['--import', partialWrite, launcher, cmd, dir], {
          env: { ...env, OUTPUT: 'original-app.js', BETWEEN: between }, encoding: 'utf8', timeout: 20000,
        })
        assert.equal(interrupted.status, 17, interrupted.stderr)
        assert.equal(fs.readFileSync(site + '/app.js', 'utf8'), '/* Previous release */')
        assert.equal(fs.existsSync(site + '/mermaid.min.js'), false)
        const pending = Buffer.from(JSON.stringify({ ...JSON.parse(saved), pending: { key: first.key } }))
        fs.writeFileSync(stateFile, pending)
        const refused = spawnSync(process.execPath, [launcher, 'close', dir], { env, encoding: 'utf8', timeout: 20000 })
        assert.equal(refused.status, 1, refused.stderr)
        assert.match(refused.stderr, /pending feedback/i)
        assert.deepEqual(fs.readFileSync(stateFile), pending)
        assert.deepEqual(workshop('status').listener, restoringListener)
        assert.equal(fs.existsSync(dir + '/pause'), false)
        fs.writeFileSync(stateFile, saved)
        const upgraded = workshop(cmd)
        assert.equal(upgraded.url, first.url)
        assert.equal(upgraded.key, first.key)
        assert.deepEqual(upgraded.listener, restoringListener)
        assert.deepEqual(workshop(cmd), upgraded)
        assert.deepEqual(fs.readFileSync(stateFile), saved)
        assert.deepEqual(assets.map(name => fs.readFileSync(site + '/' + name)), expected)
        assert.ok(!fs.readdirSync(dir).some(entry => entry.startsWith('resume-')))
      }
      for (const name of ['index.html', 'snapshot.json', ...assets]) {
        const saved = fs.readFileSync(stateFile)
        const dest = site + '/' + name
        const bytes = fs.readFileSync(dest)
        fs.unlinkSync(site + '/app.js')
        const lost = spawnSync(process.execPath, ['--import', removeDuringConfirmation, launcher, cmd, dir], {
          env: { ...env, OUTPUT: dest }, encoding: 'utf8', timeout: 20000,
        })
        assert.equal(lost.status, 1, lost.stderr)
        assert.match(lost.stderr, /review changed.*retry/i)
        assert.equal(lost.stdout, '')
        assert.equal(fs.existsSync(dest), false)
        assert.deepEqual(fs.readFileSync(stateFile), saved)
        assert.deepEqual(workshop('status').listener, restoringListener)
        assert.ok(fs.readdirSync(dir).some(entry => entry.startsWith('resume-')))
        if (name === 'index.html' || name === 'snapshot.json') fs.writeFileSync(dest, bytes)
        assert.equal(workshop(cmd).url, first.url)
        assert.deepEqual(fs.readFileSync(dest), bytes)
      }
      for (const name of ['walkthrough.html', capture]) {
        const dest = site + '/' + name
        const bytes = fs.readFileSync(dest)
        const incomplete = bytes.subarray(0, bytes.length - 1)
        fs.unlinkSync(site + '/app.js')
        const pending = spawnSync(process.execPath, ['--import', partialWrite, launcher, cmd, dir], {
          env: { ...env, OUTPUT: 'app.js' }, encoding: 'utf8', timeout: 20000,
        })
        assert.equal(pending.status, 17, pending.stderr)
        fs.writeFileSync(dest, incomplete)
        const conflict = spawnSync(process.execPath, [launcher, cmd, dir], { env, encoding: 'utf8', timeout: 20000 })
        assert.equal(conflict.status, 1, conflict.stderr)
        assert.deepEqual(fs.readFileSync(dest), incomplete)
        assert.deepEqual(workshop('status').listener, restoringListener)
        fs.unlinkSync(dest)
        assert.equal(workshop(cmd).url, first.url)
        assert.deepEqual(fs.readFileSync(dest), bytes)
      }
      for (const name of ['app.js', 'mermaid.min.js', 'NOTICE.txt', 'walkthrough.html']) {
        const dest = site + '/' + name
        const expected = fs.readFileSync(dest)
        const saved = fs.readFileSync(stateFile)
        const older = Buffer.from(cmd === 'open' ? '' : '/* Previous release */')
        fs.writeFileSync(dest, older)
        const interrupted = spawnSync(process.execPath, ['--import', partialWrite, launcher, cmd, dir], {
          env: { ...env, OUTPUT: name }, encoding: 'utf8', timeout: 20000,
        })
        assert.equal(interrupted.status, 17, interrupted.stderr)
        assert.deepEqual(fs.readFileSync(dest), older)
        fs.writeFileSync(dest, 'Independent edit')
        const conflict = spawnSync(process.execPath, [launcher, cmd, dir], { env, encoding: 'utf8', timeout: 20000 })
        assert.equal(conflict.status, 1, conflict.stderr)
        assert.match(conflict.stderr, /review changed.*retry/i)
        assert.equal(fs.readFileSync(dest, 'utf8'), 'Independent edit')
        assert.ok(fs.readdirSync(dir).some(entry => entry.startsWith('resume-')))
        fs.writeFileSync(dest, older)
        const upgraded = workshop(cmd)
        assert.equal(upgraded.url, first.url)
        assert.deepEqual(upgraded.listener, restoringListener)
        assert.deepEqual(fs.readFileSync(dest), expected)
        assert.deepEqual(fs.readFileSync(stateFile), saved)
      }
      for (const name of [...assets, 'site']) {
        const scripts = ['app.js', 'mermaid.min.js'].map(script => site + '/' + script)
        const expected = scripts.map(script => fs.readFileSync(script))
        if (name === 'site') {
          const before = JSON.parse(fs.readFileSync(stateFile))
          fs.unlinkSync(file)
          const interrupted = spawnSync(process.execPath, [
            '--import', cmd === 'open' ? afterSwitch : denied, launcher, cmd, dir,
          ], { env: { ...env, INTERRUPT_AFTER: 'state.json' }, encoding: 'utf8', timeout: 20000 })
          assert.equal(interrupted.status, 17, interrupted.stderr)
          assert.ok(JSON.parse(fs.readFileSync(stateFile)).sequence > before.sequence)
          fs.rmSync(site, { recursive: true })
        } else fs.unlinkSync(site + '/' + name)
        const saved = fs.readFileSync(stateFile)
        const survivors = [file, site + '/snapshot.json', ...assets.map(name => site + '/' + name)].filter(dest => fs.existsSync(dest))
          .map(dest => [dest, fs.readFileSync(dest), fs.statSync(dest).ino])
        const resumed = workshop(cmd)
        assert.equal(resumed.url, first.url)
        assert.equal(resumed.key, first.key)
        assert.deepEqual(resumed.listener, restoringListener)
        assert.deepEqual(fs.readFileSync(stateFile), saved)
        for (const [dest, bytes, ino] of survivors) {
          assert.deepEqual(fs.readFileSync(dest), bytes)
          assert.equal(fs.statSync(dest).ino, ino)
        }
        assertPublishedSequence(JSON.parse(saved).sequence)
        assert.deepEqual(scripts.map(script => fs.readFileSync(script)), expected)
        assert.deepEqual(fs.readFileSync(site + '/references/' + path.basename(image)), fs.readFileSync(image))
        const page = await browser.newPage()
        await page.goto(first.url)
        await page.frameLocator('#artifact').locator('.graph svg').getByText('Retry').first().waitFor({ timeout: 6500 })
        await page.goto(pathToFileURL(resumed.walkthrough).href)
        await page.locator('#next').click()
        await page.getByRole('heading', { name: 'Invitation', exact: true }).waitFor({ timeout: 6500 })
        assert.equal(await page.locator('figure img').evaluate(async img => {
          await img.decode()
          return img.naturalWidth
        }), 1)
        await page.close()
      }
      for (const name of assets) {
        const dest = site + '/' + name
        const expected = fs.readFileSync(dest)
        const saved = fs.readFileSync(stateFile)
        fs.unlinkSync(dest)
        const interrupted = spawnSync(process.execPath, ['--import', partialWrite, launcher, cmd, dir], {
          env: { ...env, OUTPUT: path.basename(name) }, encoding: 'utf8', timeout: 20000,
        })
        assert.equal(interrupted.status, 17, interrupted.stderr)
        assert.equal(fs.existsSync(dest), false)
        assert.deepEqual(workshop('status').listener, restoringListener)
        assert.equal(workshop(cmd).url, first.url)
        assert.deepEqual(fs.readFileSync(dest), expected)
        assert.deepEqual(fs.readFileSync(stateFile), saved)
      }
      for (const takeover of [false, true]) {
        const dest = site + '/' + (takeover ? capture : 'walkthrough.html')
        const saved = fs.readFileSync(stateFile)
        fs.unlinkSync(dest)
        const pending = new Promise(resolve => {
          execFile(process.execPath, ['--import', barrier, launcher, cmd, dir], {
            env: { ...env, OUTCOME: 'restore', OUTPUT: dest }, timeout: 20000,
          }, (error, stdout, stderr) => resolve({ error, stdout, stderr }))
        })
        function resume() {
          fs.writeFileSync(release, '')
          return pending
        }
        try {
          for (let n = 0; n < 200 && !fs.existsSync(waiting); n++) await delay(25)
          assert.ok(fs.existsSync(waiting))
          if (takeover) await checkCollision(first.url, resume)
          else {
            const { cache } = JSON.parse(execFileSync(process.execPath, [launcher, 'readiness']))
            stopFixture(cache, dir + '/runtime', new URL(first.url).port)
            const result = await resume()
            assert.equal(result.error?.code, 1, result.stderr)
            assert.match(result.stderr, /could not confirm.*retry/i)
          }
          assert.equal((await pending).stdout, '')
          assert.deepEqual(fs.readFileSync(stateFile), saved)
          assert.deepEqual(workshop('status').listener, restoringListener)
          assert.ok(fs.readdirSync(dir).some(name => name.startsWith('resume-')))
        } finally {
          if (!fs.existsSync(release)) await resume()
          fs.rmSync(waiting, { force: true })
          fs.unlinkSync(release)
        }
        const recovered = workshop(cmd)
        assert.equal(recovered.url, first.url)
        assert.equal(recovered.key, first.key)
        assert.deepEqual(recovered.listener, restoringListener)
        assert.equal(JSON.parse(fs.readFileSync(stateFile)).receipt, JSON.parse(saved).receipt)
        await checkServed(JSON.parse(fs.readFileSync(stateFile)).sequence)
        assert.ok(!fs.readdirSync(dir).some(name => name.startsWith('resume-')))
      }
    }
  } finally {
    await browser.close()
  }
  assert.equal(workshop('pause').listener, null)
  assert.equal(workshop('next', '1').event, 'waiting')
  for (const name of ['app.js', 'mermaid.min.js', 'NOTICE.txt', 'walkthrough.html']) {
    const dest = dir + '/site/' + name
    const prior = fs.readFileSync(stateFile)
    const previous = Buffer.from('Earlier ' + name)
    fs.writeFileSync(dest, previous)
    fs.unlinkSync(file)
    fs.writeFileSync(listenerFile, JSON.stringify(live))
    try {
      const failed = spawnSync(process.execPath, ['--import', editBeforeFallback, launcher, 'open', dir], {
        env: { ...env, ASSET: name, EDIT_FILE: dest }, encoding: 'utf8', timeout: 20000,
      })
      assert.equal(failed.status, 1, failed.stderr)
      assert.match(failed.stderr, /review changed.*retry/i)
    } finally {
      fs.unlinkSync(listenerFile)
    }
    const guard = fs.readdirSync(dir).find(entry => entry.startsWith('resume-'))
    const original = path.join(dir, guard, 'originals', 'original-' + name)
    for (const command of ['close', 'reopen']) {
      const refused = spawnSync(process.execPath, [launcher, command, dir], { env, encoding: 'utf8', timeout: 20000 })
      assert.equal(refused.status, 1, refused.stderr)
      assert.match(refused.stderr, /review changed.*retry/i)
      assert.equal(workshop('status').listener, null)
      assert.deepEqual(fs.readFileSync(original), previous)
      assert.equal(fs.readFileSync(dest, 'utf8'), 'Independent edit')
      assert.deepEqual(fs.readFileSync(stateFile), prior)
    }
    fs.writeFileSync(dest, previous)
    assert.equal(workshop('open').url, first.url)
    assert.equal(fs.existsSync(original), false)
  }
  const replacement = startWaitingListener()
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
  for (const cmd of ['open', 'reopen', 'close']) {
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
    let switched = false
    const rename = fs.renameSync
    fs.renameSync = (folder, target) => {
      if (process.env.DESTINATION && path.basename(folder).startsWith('resume-') &&
          fs.lstatSync(path.join(folder, 'current'), { throwIfNoEntry: false })?.isFile())
        throw Error('Portable cleanup interrupted')
      rename(folder, target)
      if (path.basename(folder) === 'publish' && path.basename(target) === 'current') switched = true
    }
    const readlink = fs.readlinkSync
    fs.readlinkSync = (file, ...args) => {
      const target = readlink(file, ...args)
      if (typeof target !== 'string' || !target.includes('resume-')) return target
      if (switched && process.env.UNCERTAIN && file === path.normalize(process.env.DESTINATION))
        return target.replace(path.sep + 'current' + path.sep, path.sep + 'new' + path.sep)
      const native = path.win32.normalize(target).replaceAll(path.win32.sep, path.sep)
      return native.replace('resume-', './resume-')
    }
    const install = fs.linkSync
    fs.linkSync = (from, to) => {
      if (!process.env.UNCERTAIN && process.env.DESTINATION &&
          from.includes(path.sep + 'current' + path.sep) && to === path.normalize(process.env.DESTINATION))
        throw Error('Cleanup interrupted')
      install(from, to)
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
      assert.equal(fs.readFileSync(lock, 'utf8'), String(interrupted.pid))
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
      const attempt = (cmd, ...flags) => new Promise(resolve => {
        execFile(process.execPath, [launcher, cmd, dir, ...flags], { env, timeout: 5000 },
          (error, stdout, stderr) => resolve({ status: error?.code, stderr }))
      })
      const pause = ['conflict', 'silent', 'success'].includes(outcome) && attempt('pause')
      const contenders = ['open', 'reopen'].map(cmd => attempt(cmd, ...illustrated))
      await checkRevision()
      assert.equal(workshop('status').listener, null)
      assert.equal((await (await lifecycle()).json()).active, false)
      if (pause) {
        const paused = await pause
        assert.equal(paused.status, 1, paused.stderr)
        assert.match(paused.stderr, /resuming.*retry pause/i)
        assert.equal(fs.existsSync(dir + '/pause'), false)
        await checkRevision()
      }
      for (const other of await Promise.all(contenders)) {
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
  const deliveries = temp + '/deliveries'
  async function waitForReceipt(file, clearing) {
    for (let n = 0; n < 100; n++) {
      if (!clearing || fs.readFileSync(deliveries, 'utf8').includes('failed')) {
        try {
          const saved = fs.readFileSync(file)
          if (JSON.parse(saved).receipt) return saved
        } catch (error) {
          if (error.code !== 'ENOENT') throw error
        }
      }
      await delay(50)
    }
    return fs.readFileSync(file)
  }
  const deliveryFailures = {
    missing: [404, { error: 'session not found' }],
    absent: [200, { status: 'missing' }],
    ended: [409, { status: 'ended' }],
  }
  const replies = ['direct', 'generated', 'fallback', 'continuation']
  const failures = ['receipt', 'confirmation', 'publication', 'rollback', 'round', ...Object.keys(deliveryFailures)]
  for (const failure of failures) for (const kind of deliveryFailures[failure] ? [...replies, 'illustration'] : replies) {
    const blocked = failure === 'publication'
    const clearing = failure === 'receipt'
    const stateFile = dir + '/state.json'
    if (kind === 'continuation') {
      const state = JSON.parse(fs.readFileSync(stateFile))
      state.followUp = { kind: 'pending' }
      state.base.questions[0].picked = true
      fs.writeFileSync(stateFile, JSON.stringify(state))
    }
    const { rounds } = JSON.parse(fs.readFileSync(stateFile))
    const record = kind === 'continuation' ? rounds.at(-1).id + '-review' : 'r' + (rounds.length + 1)
    const round = dir + '/' + record + '.json'
    const leftover = round + '.new'
    fs.writeFileSync(leftover, 'Interrupted round', { flag: 'wx' })
    const answer = kind === 'continuation' ? { kind: 'review', summary: 'Review complete.' }
      : kind === 'fallback' ? {} : { changes: [], reply: 'Fixture response' }
    const currentDesign = dir + '/current.json'
    fs.writeFileSync(main, `
      if (${kind === 'continuation'}) require('node:fs').renameSync(${JSON.stringify(currentDesign + '.held')}, ${JSON.stringify(currentDesign)})
      require('node:fs').appendFileSync(${JSON.stringify(deliveries)}, 'generate ')
      console.log(${JSON.stringify(JSON.stringify(answer))})
    `)
    fs.writeFileSync(deliveries, '')
    const faults = failure === 'confirmation' && ['generated', 'fallback'].includes(kind)
      ? kind === 'generated' ? ['write', 'link'] : ['link', 'write'] : []
    const attempts = round + '.design-failures'
    const lockFailures = deliveries + '.' + kind + '.lock'
    const delivery = preload(kind + '.mjs', `
      import ${JSON.stringify(fault)}
      import fs from 'node:fs'
      import path from 'node:path'
      import http from 'node:http'
      import { Readable } from 'node:stream'
      import { syncBuiltinESMExports } from 'node:module'
      const request = http.request
      const marker = ${JSON.stringify(deliveries)}
      const faults = ${JSON.stringify(faults)}
      const design = ${JSON.stringify(dir + '/pending.json')}
      const attempts = ${JSON.stringify(attempts)}
      function recordFault() {
        const { pending } = JSON.parse(fs.readFileSync(${JSON.stringify(stateFile)}))
        fs.appendFileSync(attempts, faults.shift() + ' ' + pending.key + '\\n')
      }
      const open = fs.openSync
      const link = fs.linkSync
      fs.openSync = (file, flags, ...args) => {
        if (file === design + '.new' && faults[0] === 'write') {
          recordFault()
          flags = fs.constants.O_CREAT | fs.constants.O_EXCL | fs.constants.O_RDONLY
        }
        return open(file, flags, ...args)
      }
      fs.linkSync = (from, to) => {
        if (to === design && faults[0] === 'link') {
          recordFault()
          return link(from, from + '/pending.json')
        }
        return link(from, to)
      }
      if (${failure === 'rollback'}) {
        const install = fs.linkSync
        const unlink = fs.unlinkSync
        function denied(file, operation) {
          const folder = path.dirname(file)
          const mode = fs.statSync(folder).mode
          fs.chmodSync(folder, 0o500)
          try {
            return operation()
          } catch (error) {
            fs.appendFileSync(attempts, error.syscall + ' ' + error.code + ' ')
            throw error
          } finally {
            fs.chmodSync(folder, mode)
          }
        }
        fs.linkSync = (from, to) => {
          if (!to.endsWith('/current')) return install(from, to)
          fs.linkSync = install
          const staging = path.dirname(to)
          fs.unlinkSync = file => {
            if (!file.startsWith(staging + '/')) return unlink(file)
            fs.unlinkSync = unlink
            return denied(file, () => unlink(file))
          }
          return denied(to, () => install(from, to))
        }
      }
      if (${failure === 'round'}) {
        const round = ${JSON.stringify(round)}
        for (const method of ['renameSync', 'linkSync']) {
          const install = fs[method]
          fs[method] = (from, to) => {
            if (to !== round && !(method === 'renameSync' && to.startsWith(round + '.new-'))) return install(from, to)
            fs[method] = install
            fs.mkdirSync(to)
            try {
              return install(from, to)
            } catch (error) {
              fs.writeFileSync(round + (method === 'renameSync' ? '.failed' : '.link-failed'), error.code)
              throw error
            } finally {
              fs.rmdirSync(to)
            }
          }
        }
      }
      if (${kind === 'continuation'}) {
        const unlink = fs.unlinkSync
        fs.unlinkSync = file => {
          unlink(file)
          if (file !== ${JSON.stringify(dir + '/session.lock')}) return
          fs.unlinkSync = unlink
          fs.renameSync(${JSON.stringify(currentDesign)}, ${JSON.stringify(currentDesign + '.held')})
        }
      }
      http.request = (url, options, callback) => {
        if (url.includes('/api/poll?')) {
          const prompts = ${kind === 'illustration'} ? [{ uid: 'item', tag: 'button', prompt: 'Show another example for Q1' }]
            : [{ uid: 'item', tag: '${kind === 'direct' ? 'layout-warnings' : 'message'}', prompt: 'Explain this choice.' }]
          const body = Buffer.from(JSON.stringify({ status: 'feedback', prompts }))
          const response = Object.assign(Readable.from([body]), { statusCode: 200 })
          response.end = () => callback(response)
          return response
        }
        if (url.endsWith('/agent-reply')) {
          fs.appendFileSync(marker, 'post ')
          const unavailable = ${JSON.stringify(deliveryFailures[failure])}
          if (unavailable) {
            const [statusCode, payload] = unavailable
            const response = Object.assign(Readable.from([Buffer.from(JSON.stringify(payload))]), { statusCode })
            response.end = () => {
              fs.appendFileSync(marker, '${failure}')
              callback(response)
            }
            return response
          }
        }
        return request(url, options, callback)
      }
      syncBuiltinESMExports()
      const json = Response.prototype.json
      Response.prototype.json = async function () {
        const result = await json.call(this)
        if (result?.status === 'sent') {
          fs.appendFileSync(marker, 'sent')
          if (!${clearing}) throw Error('Confirmation interrupted')
          const install = fs.linkSync
          fs.linkSync = (from, to) => {
            if (path.resolve(to) === ${JSON.stringify(path.resolve(stateFile))} && !JSON.parse(fs.readFileSync(from)).receipt) {
              if (${kind === 'direct'}) {
                const lock = ${JSON.stringify(dir + '/session.lock')}
                for (const method of ['unlinkSync', 'openSync']) {
                  const operation = fs[method]
                  fs[method] = (file, ...args) => {
                    if (file !== lock || (method === 'openSync' && args[0] !== 'wx')) return operation(file, ...args)
                    fs[method] = operation
                    const folder = path.dirname(lock)
                    const mode = fs.statSync(folder).mode
                    fs.chmodSync(folder, 0o555)
                    try {
                      return operation(file, ...args)
                    } catch (error) {
                      fs.appendFileSync(${JSON.stringify(lockFailures)}, method + ' ' + error.code + ' ')
                      throw error
                    } finally {
                      fs.chmodSync(folder, mode)
                    }
                  }
                }
              }
              if (${kind === 'generated'}) {
                const unlink = fs.unlinkSync
                const renew = fs.futimesSync
                fs.unlinkSync = file => {
                  if (file === ${JSON.stringify(dir + '/session.lock')}) throw Object.assign(Error('Read only'), { code: 'EROFS' })
                  return unlink(file)
                }
                fs.futimesSync = (fd, ...args) => {
                  const entry = fs.fstatSync(fd)
                  if (entry.ino !== fs.statSync(${JSON.stringify(listenerFile)}).ino) return renew(fd, ...args)
                  fs.unlinkSync = unlink
                  fs.futimesSync = renew
                  fs.writeFileSync(${JSON.stringify(lockFailures)}, String(entry.mtimeMs))
                  throw Object.assign(Error('Read only'), { code: 'EROFS' })
                }
              }
              fs.appendFileSync(marker, ' failed')
              throw Error('Confirmation write interrupted')
            }
            return install(from, to)
          }
        }
        return result
      }
    `)
    const earlierSnapshot = fs.readFileSync(dir + '/site/snapshot.json')
    const obstruction = dir + '/site/snapshot.json.blocked'
    if (blocked) fs.mkdirSync(obstruction)
    const viewer = clearing ? await chromium.launch({ executablePath: process.env.CHROME }) : null
    let listener
    try {
      const chat = await viewer?.newPage()
      if (chat) {
        await chat.goto(first.url)
        await chat.frameLocator('#artifact').locator('h1').waitFor({ timeout: 6500 })
      }
      listener = JSON.parse(execFileSync(process.execPath, [launcher, 'open', dir, ...route], {
        env: { ...env, DELIVERY: delivery }, timeout: 20000,
      })).listener
      if (failure === 'rollback') {
        for (let n = 0; n < 100 && !(fs.existsSync(attempts) && fs.readFileSync(attempts, 'utf8').includes('unlink')); n++) await delay(50)
        assert.equal(fs.readFileSync(attempts, 'utf8'), 'link EACCES unlink EACCES ')
        const staging = path.join(dir, fs.readdirSync(dir).find(entry => entry.startsWith('resume-')))
        assert.deepEqual(fs.readFileSync(path.join(staging, 'original/state.json')), fs.readFileSync(stateFile))
        assert.ok(fs.existsSync(path.join(staging, 'new/state.json')))
        const stamp = fs.statSync(listenerFile).mtimeMs
        for (let n = 0; n < 60 && fs.statSync(listenerFile).mtimeMs === stamp; n++) await delay(50)
        assert.ok(fs.statSync(listenerFile).mtimeMs > stamp)
        assert.deepEqual(workshop('status').listener, listener)
        assert.deepEqual(workshop('open').listener, listener)
        assert.equal(fs.existsSync(staging), false)
      }
      if (blocked) {
        const committed = await waitForReceipt(stateFile, false)
        const { sequence, receipt } = JSON.parse(committed)
        assert.ok(receipt)
        const stamp = fs.statSync(listenerFile).mtimeMs
        for (let n = 0; n < 60 && fs.statSync(listenerFile).mtimeMs === stamp; n++) await delay(50)
        assert.ok(fs.statSync(listenerFile).mtimeMs > stamp)
        assert.ok(JSON.parse(fs.readFileSync(dir + '/site/snapshot.json')).sequence < sequence)
        assert.deepEqual(workshop('status').listener, listener)
        fs.rmdirSync(obstruction)
        const resumed = workshop(kind === 'direct' || kind === 'fallback' ? 'open' : 'reopen')
        assert.deepEqual(resumed.listener, listener)
        assertPublishedSequence(sequence)
        assert.deepEqual(fs.readFileSync(stateFile), committed)
      } else if (clearing) {
        const restored = await waitForReceipt(stateFile, true)
        assert.match(fs.readFileSync(deliveries, 'utf8'), /post sent failed$/)
        const reply = JSON.parse(restored).receipt.split('\n')[0]
        const visible = chat.locator('#chatLog').getByText(reply, { exact: false })
        await visible.first().waitFor({ timeout: 6500 })
        assert.equal(await visible.count(), 1)
        const stamp = fs.statSync(listenerFile).mtimeMs
        for (let n = 0; n < 60 && fs.statSync(listenerFile).mtimeMs === stamp; n++) await delay(50)
        assert.ok(fs.statSync(listenerFile).mtimeMs > stamp)
      } else {
        const outcome = deliveryFailures[failure] ? failure : 'sent'
        for (let n = 0; n < 100 && !fs.readFileSync(deliveries, 'utf8').includes(outcome); n++) await delay(50)
      }
    } finally {
      await viewer?.close()
    }
    if (!blocked && (kind === 'direct' || kind === 'generated')) {
      const before = JSON.parse(fs.readFileSync(stateFile))
      assert.ok(before.sequence > JSON.parse(earlierSnapshot).sequence)
      fs.writeFileSync(dir + '/site/snapshot.json', earlierSnapshot)
      const resumed = workshop(kind === 'direct' ? 'open' : 'reopen')
      assert.deepEqual(resumed.listener, listener)
      const after = JSON.parse(fs.readFileSync(stateFile))
      assert.equal(after.receipt, before.receipt)
      assertPublishedSequence(after.sequence)
    }
    const pending = fs.readFileSync(stateFile)
    const receipt = JSON.parse(pending).receipt
    const expected = { direct: /Layout diagnostics/, generated: /Fixture response/, fallback: /could not produce/, continuation: /Review complete/, illustration: /update this example/ }
    assert.match(receipt, expected[kind])
    if (faults.length) {
      const entries = fs.readFileSync(attempts, 'utf8').trim().split('\n')
      const key = entries[0].split(' ')[1]
      assert.ok(key)
      assert.deepEqual(entries, faults.map(name => name + ' ' + key))
    }
    if (failure === 'round') assert.equal(fs.readFileSync(round + '.failed', 'utf8'), 'EISDIR')
    if (failure === 'round') assert.equal(fs.readFileSync(round + '.link-failed', 'utf8'), 'EEXIST')
    assert.equal(fs.readFileSync(leftover, 'utf8'), 'Interrupted round')
    fs.unlinkSync(leftover)
    const stamp = fs.statSync(listenerFile).mtimeMs
    for (let n = 0; n < 60 && fs.statSync(listenerFile).mtimeMs === stamp; n++) await delay(50)
    assert.ok(fs.statSync(listenerFile).mtimeMs > stamp)
    if (clearing && kind === 'direct') assert.equal(fs.readFileSync(lockFailures, 'utf8'), 'unlinkSync EACCES openSync EACCES ')
    if (clearing && kind === 'generated') assert.ok(fs.statSync(listenerFile).mtimeMs > Number(fs.readFileSync(lockFailures)))
    const stampBeforeStatus = fs.statSync(stateFile).mtimeMs
    const status = workshop('status')
    assert.deepEqual(status.listener, listener)
    assert.match(status.replyPending, /unconfirmed.*pause DIR.*pending.*check the conversation.*retry.*missing.*next DIR.*already visible.*duplicate/i)
    assert.doesNotMatch(JSON.stringify(status), expected[kind])
    assert.equal(fs.statSync(stateFile).mtimeMs, stampBeforeStatus)
    for (const cmd of ['open', 'reopen']) assert.deepEqual(workshop(cmd), status)
    assert.deepEqual(fs.readFileSync(stateFile), pending)
    if (blocked) assert.equal(fs.readFileSync(deliveries, 'utf8'), kind === 'direct' ? '' : 'generate ')
    else if (clearing) assert.equal(fs.readFileSync(deliveries, 'utf8'), kind === 'direct' ? 'post sent failed' : 'generate post sent failed')
    else if (deliveryFailures[failure]) assert.equal(fs.readFileSync(deliveries, 'utf8'), (kind === 'direct' ? 'post ' : 'generate post ') + failure)
    else assert.equal(fs.readFileSync(deliveries, 'utf8'), kind === 'direct' ? 'post sent' : 'generate post sent')
    assert.equal(workshop('pause').listener, null)
    assert.deepEqual(fs.readFileSync(stateFile), pending)
    assert.equal(workshop('status').replyPending, status.replyPending)
    if (kind === 'continuation') {
      const closed = workshop('close')
      const saved = fs.readFileSync(stateFile)
      const stamp = fs.statSync(stateFile).mtimeMs
      const ended = workshop('status')
      assert.equal(ended.ended, true)
      assert.deepEqual(ended, closed)
      assert.match(ended.replyPending, /unconfirmed.*pause DIR.*pending.*check the conversation.*retry.*missing.*ended.*reopen DIR only at the operator.s request.*next DIR.*already visible.*duplicate/i)
      assert.doesNotMatch(JSON.stringify(ended), expected[kind])
      assert.equal(fs.statSync(stateFile).mtimeMs, stamp)
      assert.deepEqual(workshop('next', '1'), ended)
      assert.deepEqual(fs.readFileSync(stateFile), saved)
      assert.equal(JSON.parse(saved).receipt, receipt)
      const reopened = JSON.parse(execFileSync(process.execPath, ['--import', fault, launcher, 'reopen', dir]))
      assert.equal(reopened.ended, false)
      assert.equal(reopened.replyPending, status.replyPending)
      assert.equal(JSON.parse(fs.readFileSync(stateFile)).receipt, receipt)
    }
    assert.equal(workshop('next', '1').event, 'waiting')
    assert.equal('replyPending' in workshop('status'), false)
    assert.equal(JSON.parse(fs.readFileSync(stateFile)).receipt, undefined)
  }
  const activeReview = JSON.parse(execFileSync(process.execPath, [launcher, 'open', dir, ...route], {
    env, timeout: 20000,
  }))
  const snapshot = dir + '/site/snapshot.json'
  const runtime = ['app.js', 'mermaid.min.js', 'NOTICE.txt'].map(name => dir + '/site/' + name)
  const expected = runtime.map(name => fs.readFileSync(name))
  const older = runtime.map(name => Buffer.from('Previous ' + path.basename(name)))
  const published = () => [stateFile, file, snapshot].map(name => fs.readFileSync(name))
  for (const cmd of ['open', 'reopen']) {
    const briefFile = dir + '/brief.md'
    const tour = dir + '/site/walkthrough.html'
    for (const dest of [stateFile, briefFile, tour, snapshot, file]) {
      const [saved, page, data] = published()
      const walkthrough = fs.readFileSync(tour)
      const previousBrief = fs.readFileSync(briefFile)
      const prior = JSON.parse(saved)
      const brief = prior.brief + '\nUpdated browser draft ' + randomUUID()
      if (dest === snapshot) runtime.forEach((name, i) => fs.writeFileSync(name, older[i]))
      const round = dir + '/r' + (prior.rounds.length + 1) + '.json'
      fs.writeFileSync(round + '.new', 'Interrupted brief', { flag: 'wx' })
      fs.mkdirSync(dest + '.blocked')
      try {
        const response = await fetch(first.url.replace('/session/', '/api/') + '/brief', {
          method: 'POST', headers: { origin, connection: 'close', 'content-type': 'application/json' },
          body: JSON.stringify({ action: 'save', key: prior.key, brief, notes: [] }), signal: AbortSignal.timeout(15000),
        })
        assert.equal(response.status, 409)
        const { error } = await response.json()
        assert.equal(JSON.parse(fs.readFileSync(round)).brief, brief)
        assert.equal(fs.readFileSync(round + '.new', 'utf8'), 'Interrupted brief')
        fs.unlinkSync(round + '.new')
        if (dest === stateFile) assert.doesNotMatch(error, /review was saved/i)
        else assert.match(error, /review was saved.*Open the review again to finish publishing\. E[A-Z]+:/)
      } finally {
        fs.rmdirSync(dest + '.blocked')
      }
      if (dest === stateFile) {
        assert.deepEqual(published(), [saved, page, data])
        assert.deepEqual(fs.readFileSync(tour), walkthrough)
        assert.deepEqual(fs.readFileSync(briefFile), previousBrief)
        const unchanged = workshop(cmd)
        assert.deepEqual(fs.readFileSync(unchanged.finalBrief), previousBrief)
        assert.deepEqual(fs.readFileSync(unchanged.walkthrough), walkthrough)
        assert.deepEqual(unchanged.listener, activeReview.listener)
        fs.writeFileSync(briefFile, 'Independent brief')
        fs.writeFileSync(tour, walkthrough.toString().replaceAll('PStack Workshop', 'Workshop'))
        assert.notDeepEqual(fs.readFileSync(dir + '/site/walkthrough.html'), walkthrough)
        const recovered = workshop(cmd)
        assert.equal(recovered.url, first.url)
        assert.equal(recovered.key, prior.key)
        assert.deepEqual(recovered.listener, activeReview.listener)
        assert.deepEqual(fs.readFileSync(dir + '/site/walkthrough.html'), walkthrough)
        assert.equal(fs.readFileSync(recovered.finalBrief, 'utf8'), 'Independent brief')
        fs.writeFileSync(briefFile, previousBrief)
        assert.deepEqual(published(), [saved, page, data])
        continue
      }
      const committedBytes = fs.readFileSync(stateFile)
      const committed = JSON.parse(committedBytes)
      assert.equal(committed.brief, brief)
      assert.ok(committed.sequence > prior.sequence)
      assert.deepEqual(fs.readFileSync(file), page)
      if (dest !== file) assert.deepEqual(fs.readFileSync(snapshot), data)
      else assert.equal(JSON.parse(fs.readFileSync(snapshot)).sequence, committed.sequence)
      const original = fs.readFileSync(dest)
      fs.writeFileSync(dest, 'Independent edit')
      const conflict = spawnSync(process.execPath, [launcher, cmd, dir], { env, encoding: 'utf8', timeout: 20000 })
      assert.equal(conflict.status, 1, conflict.stderr)
      assert.match(conflict.stderr, /review changed.*retry/i)
      assert.equal(fs.readFileSync(dest, 'utf8'), 'Independent edit')
      assert.deepEqual(workshop('status').listener, activeReview.listener)
      fs.writeFileSync(dest, original)
      if (dest === snapshot) {
        const guard = fs.readdirSync(dir).find(name => name.startsWith('resume-') && fs.existsSync(path.join(dir, name, 'originals')))
        assert.ok(guard)
        const originals = runtime.map(name => path.join(dir, guard, 'originals', 'original-' + path.basename(name)))
        assert.deepEqual(originals.map(name => fs.readFileSync(name)), older)
        fs.writeFileSync(runtime[0], 'Independent runtime edit')
        for (const retry of ['open', 'reopen']) {
          const refusal = spawnSync(process.execPath, [launcher, retry, dir], { env, encoding: 'utf8', timeout: 20000 })
          assert.equal(refusal.status, 1, refusal.stderr)
          assert.match(refusal.stderr, /review changed.*app\.js.*retry/i)
          assert.equal(fs.readFileSync(runtime[0], 'utf8'), 'Independent runtime edit')
          assert.deepEqual(originals.map(name => fs.readFileSync(name)), older)
          assert.deepEqual(fs.readFileSync(stateFile), committedBytes)
          assert.deepEqual(workshop('status').listener, activeReview.listener)
        }
        fs.writeFileSync(runtime[0], older[0])
      }
      const resumed = workshop(cmd)
      assert.ok(fs.readFileSync(resumed.finalBrief, 'utf8').includes(brief.split('\n').at(-1)))
      assert.ok(fs.readFileSync(resumed.walkthrough, 'utf8').includes(brief.split('\n').at(-1)))
      assert.equal(resumed.url, first.url)
      assert.equal(resumed.key, committed.key)
      assert.deepEqual(resumed.listener, activeReview.listener)
      const current = published()
      const sequence = JSON.parse(current[0]).sequence
      assertPublishedSequence(sequence)
      assert.equal(JSON.parse(current[2]).brief, brief)
      const payload = current[1].toString().match(/<script[^>]* id="payload">([^<]+)<\/script>/)[1]
      assert.equal(JSON.parse(payload).brief, brief)
      await checkServed(sequence)
      assert.deepEqual(workshop(cmd), resumed)
      assert.deepEqual(published(), current)
      if (dest === snapshot) {
        assert.deepEqual(current[0], committedBytes)
        assert.deepEqual(runtime.map(name => fs.readFileSync(name)), expected)
        assert.ok(!fs.readdirSync(dir).some(name => name.startsWith('resume-')))
        fs.writeFileSync(snapshot, data)
        const flags = cmd === 'open' ? [] : ['--import', denied]
        const failed = spawnSync(process.execPath, [...flags, '--import', editDuringStartup, launcher, cmd, dir], {
          env: { ...env, EDIT_FILE: snapshot, OUTPUT: '1' }, encoding: 'utf8', timeout: 20000,
        })
        assert.equal(failed.status, 1, failed.stderr)
        assert.match(failed.stderr, /review changed.*retry/i)
        assert.equal(fs.readFileSync(snapshot, 'utf8'), 'Independent output')
        assert.deepEqual(fs.readFileSync(stateFile), current[0])
        assert.deepEqual(workshop('status').listener, activeReview.listener)
        assert.ok(fs.readdirSync(dir).some(name => name.startsWith('resume-')))
        fs.writeFileSync(snapshot, data)
        const recovered = JSON.parse(execFileSync(process.execPath, [...flags, launcher, cmd, dir], { env, timeout: 20000 }))
        assert.deepEqual(recovered.listener, activeReview.listener)
        assertPublishedSequence(JSON.parse(fs.readFileSync(stateFile)).sequence)
        assert.equal(JSON.parse(fs.readFileSync(snapshot)).brief, brief)
        assert.ok(!fs.readdirSync(dir).some(name => name.startsWith('resume-')))
      }
    }
  }
  assert.equal(workshop('pause').listener, null)
  await checkPublicationConflicts()
  const retained = path.join(temp, 'unconfirmed')
  fs.mkdirSync(retained)
  const identity = createHash('sha256').update(path.join(retained, 'runtime', 'state.json')).digest('hex').slice(0, 16)
  for (const outcome of ['refused', 'reset', 'accepted', 'unrelated']) {
    const posts = []
    const server = createServer((req, res) => {
      if (req.method === 'POST') {
        posts.push(req.url)
        if (outcome === 'reset') return req.socket.destroy()
        res.writeHead(outcome === 'accepted' ? 200 : 503).end()
      } else res.end(JSON.stringify({ app: 'lavish-axi', state_id: outcome === 'unrelated' ? 'other' : identity }))
    })
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
    try {
      const origin = 'http://127.0.0.1:' + server.address().port
      const failure = Error('Primary failure')
      const cleanup = Error('Close failed')
      await assert.rejects(withReview(retained, retained, origin, () => { throw cleanup }, async () => { throw failure }),
        error => error instanceof AggregateError && error.errors[0] === failure && error.errors[1] === cleanup && error.errors.length === 3)
      assert.deepEqual(posts, outcome === 'unrelated' ? [] : ['/shutdown'])
      assert.ok(fs.existsSync(retained))
      assert.ok((await request(origin + '/health')).ok)
    } finally {
      await new Promise(resolve => server.close(resolve))
    }
  }
  fs.rmdirSync(retained)
  const isolated = path.join(temp, 'cleanup')
  const fixture = JSON.parse(execFileSync(process.execPath, [launcher, 'open', isolated, scripts + '/workshop/example.json']))
  const primary = Error('Fixture failed')
  const close = () => execFileSync(process.execPath, [launcher, 'close', isolated], { stdio: 'pipe' })
  await assert.rejects(withReview(isolated, isolated, fixture.url, close, async () => {
    fs.writeFileSync(isolated + '/feedback-1.json', '[]')
    throw primary
  }), error => error === primary)
  assert.equal(fs.existsSync(isolated), false)
  for (let n = 0; n < 60 && await request(fixture.url).catch(() => null); n++) await delay(50)
  await assert.rejects(request(fixture.url), error => error.cause?.code === 'ECONNREFUSED')
})
