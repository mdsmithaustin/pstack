import { stopFixture, withReview } from './fixture.mjs'
import assert from 'node:assert/strict'
import { execFile, execFileSync } from 'node:child_process'
import { once } from 'node:events'
import fs from 'node:fs'
import { createServer, get } from 'node:http'
import { connect } from 'node:net'
import os from 'node:os'
import path from 'node:path'
import { chromium } from 'playwright'
import { pathToFileURL } from 'node:url'
import { promisify } from 'node:util'
import { setTimeout as delay } from 'node:timers/promises'

const scripts = path.resolve(import.meta.dirname, '../../skills/workshop/scripts')
const launcher = scripts + '/workshop.mjs'
const { cache } = JSON.parse(execFileSync(process.execPath, [launcher, 'readiness']))
const temp = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-disconnect-')))
const dir = temp + '/review'
const workshop = (cmd, ...args) => JSON.parse(execFileSync(process.execPath, [launcher, cmd, dir, ...args]))
const first = workshop('open', scripts + '/workshop/example.json')
const { origin, port } = new URL(first.url)
async function assertStopped() {
  await assert.rejects(fetch(origin + '/health'))
  const socket = connect({ host: '127.0.0.1', port })
  try {
    await assert.rejects(once(socket, 'connect', { signal: AbortSignal.timeout(3000) }), { code: 'ECONNREFUSED' })
  } finally {
    socket.destroy()
  }
}

await withReview(temp, dir, first.url, () => workshop('close'), async () => {
  // On e50de193 an active poll looked like an interrupted request.
  const query = new URLSearchParams({ file: dir + '/site/index.html', owner: 'reviewer', timeoutMs: '15000' })
  const controller = new AbortController()
  const held = fetch(origin + '/api/poll?' + query, { signal: controller.signal }).catch(() => null)
  try {
    const signal = AbortSignal.timeout(5000)
    for (;;) {
      const response = await fetch(origin + '/health', { signal })
      const { listeners } = await response.json()
      if (listeners.some(holder => holder.label === 'reviewer')) break
      await delay(50)
    }
    await assert.rejects(promisify(execFile)(process.execPath, [launcher, 'next', dir, '1']),
      error => error.code === 1 && /active poll listener.*reviewer/i.test(error.stderr))
  } finally {
    controller.abort()
    await held
  }
  const health = await (await fetch(origin + '/health', { headers: { connection: 'close' } })).text()
  stopFixture(cache, dir + '/runtime', port)

  // On 0de983c2 a disconnected editor could leave a saved review marked ended.
  const saved = fs.readFileSync(dir + '/state.json')
  const legacy = temp + '/legacy'
  fs.mkdirSync(legacy)
  const base = {
    title: 'Working brief', focus: 'Brief', delivery: null, architecture: [], guarantee: 'open', summary: '',
    questions: [], edges: [], cases: [], tasks: [], unknowns: [], views: [], experiments: [],
  }
  fs.writeFileSync(legacy + '/state.json', JSON.stringify({ ...JSON.parse(saved), workspace: undefined, base }))
  assert.equal(JSON.parse(execFileSync(process.execPath, [launcher, 'status', legacy])).key, first.key)
  fs.rmSync(dir + '/modules', { recursive: true, force: true })
  assert.equal(workshop('status').key, first.key)
  assert.equal(fs.existsSync(dir + '/modules'), false)
  assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
  const endpoint = first.url.replace('/session/', '/api/')
  const reply = new URL(endpoint).pathname + '/agent-reply'
  const requests = []
  const listener = dir + '/listener.json'
  const pause = dir + '/pause'
  async function refused(command, expected = [], guidance = /retry/i) {
    const before = fs.readFileSync(dir + '/state.json')
    const args = ['next', 'exchange'].includes(command) ? ['1'] : []
    await assert.rejects(promisify(execFile)(process.execPath, [launcher, command, dir, ...args], { timeout: 15000 }),
      error => error.code === 1 && error.stderr.includes(port) && /retry/i.test(error.stderr) && guidance.test(error.stderr))
    if (command === 'close') assert.equal(fs.existsSync(pause), false)
    assert.deepEqual(requests.splice(0), expected)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), before)
  }
  const pending = Buffer.from(JSON.stringify({ ...JSON.parse(saved), receipt: 'Review updated.' }))
  const socketHealth = new WeakMap()
  const expectedId = JSON.parse(health).state_id
  let partial = false
  let stall = false
  let identity = health
  let status = 200
  let disappear = false
  let holdPoll, holdShutdown
  let acknowledge = false
  let dropProbe = false
  let probes = 0
  let afterReply
  const server = createServer((req, res) => {
    const route = req.url.split('?')[0]
    if (route !== '/health' || req.method !== 'GET') {
      const probe = socketHealth.get(req.socket)
      requests.push([req.method, route, probe?.status === 200 && probe.stateId === expectedId])
      if (afterReply === 'missing') return res.writeHead(404).end(JSON.stringify({ error: 'session not found' }))
      if (afterReply === 'absent') return res.end(JSON.stringify({ status: 'missing' }))
      if (afterReply === 'ended') return res.writeHead(409).end(JSON.stringify({ status: 'ended' }))
      if (afterReply === 'free') server.close()
      if (afterReply === 'busy') identity = JSON.stringify({ ...JSON.parse(health), state_id: 'other' })
      if (holdPoll && route === '/api/poll') return holdPoll(req.socket)
      if (holdShutdown && route === '/shutdown') return holdShutdown(req.socket)
      if (acknowledge && route === '/shutdown') {
        dropProbe = true
        return res.end(JSON.stringify({ status: 'shutting-down' }))
      }
      if (!partial) return req.socket.destroy()
      res.writeHead(200, { 'Content-Type': 'application/json' })
      res.write('{"status":')
      if (!stall) setTimeout(() => req.socket.resetAndDestroy(), 50)
      return
    }
    probes++
    if (dropProbe) {
      dropProbe = false
      return req.socket.destroy()
    }
    if (disappear) server.close()
    res.writeHead(status, { 'Content-Type': 'application/json', Connection: partial ? 'keep-alive' : 'close' })
    if (stall && !partial) return res.write('{"app":')
    socketHealth.set(req.socket, { status, stateId: JSON.parse(identity).state_id })
    res.end(identity)
  })
  const listen = () => new Promise((resolve, reject) => server.once('error', reject).listen(Number(port), '127.0.0.1', resolve))
  await listen()
  try {
    for (const command of ['close', 'reopen']) await refused(command)
    stall = true
    await refused('next')
    stall = false
    partial = true
    for (const command of ['open', 'reopen', 'close']) {
      const endpoint = command === 'close' ? '/shutdown' : '/api/sessions'
      await refused(command, [['POST', endpoint, true]])
    }
    holdShutdown = socket => {
      dropProbe = true
      socket.destroy()
    }
    await refused('close', [['POST', '/shutdown', true]], /editor disconnected/i)
    assert.equal(dropProbe, false)
    holdShutdown = undefined
    afterReply = 'busy'
    await refused('close', [['POST', '/shutdown', true]], /is in use.*port is free/i)
    afterReply = undefined
    identity = health
    acknowledge = true
    await refused('close', [['POST', '/shutdown', true]], /shutdown/i)
    assert.equal(dropProbe, false)
    assert.equal(server.listening, true)
    acknowledge = false
    const competing = Buffer.from(JSON.stringify({ ...JSON.parse(pending), workspace: crypto.randomUUID(), key: crypto.randomUUID() }))
    const published = fs.readFileSync(dir + '/site/snapshot.json')
    fs.writeFileSync(dir + '/state.json', competing)
    try {
      for (const command of ['next', 'exchange', 'reply', 'revise', 'preview', 'resolve']) {
        const args = command === 'resolve' ? [] : ['1']
        await assert.rejects(promisify(execFile)(process.execPath, [launcher, command, dir, ...args]),
          error => error.code === 1 && /review changed.*retry/i.test(error.stderr))
        assert.deepEqual(requests.splice(0), [])
        assert.deepEqual(fs.readFileSync(dir + '/state.json'), competing)
        assert.deepEqual(fs.readFileSync(dir + '/site/snapshot.json'), published)
        assert.equal(fs.existsSync(dir + '/request.json'), false)
      }
    } finally {
      fs.writeFileSync(dir + '/state.json', saved)
    }
    const poll = [['GET', '/api/poll', true]]
    await refused('next', poll)
    await refused('next', poll, /feedback.*resend/i)
    stall = true
    await refused('next', poll)
    stall = false
    identity = JSON.stringify({ ...JSON.parse(health), state_id: 'other' })
    await refused('next', [], /port is free.*open DIR/i)
    fs.writeFileSync(dir + '/state.json', pending)
    await refused('next', [], /port is free.*open DIR.*check the conversation/i)
    identity = health
    await refused('next', [['POST', reply, true]], /check the conversation/i)
    fs.writeFileSync(listener, JSON.stringify({ pid: process.pid }))
    await refused('resolve', [['POST', reply, true]], /pause DIR.*check the conversation.*retry/i)
    fs.rmSync(listener)
    await refused('next', [['POST', reply, true]], /already visible.*duplicate/i)
    await refused('next', [['POST', reply, true]], /pause DIR.*receipt stays pending.*revise.*browser brief edits.*status DIR/i)
    partial = false
    await refused('next')
    fs.writeFileSync(dir + '/state.json', saved)
    status = 503
    fs.writeFileSync(listener, JSON.stringify({ pid: process.pid }))
    for (const command of ['open', 'reopen']) await refused(command)
  } finally {
    fs.rmSync(listener, { force: true })
    await new Promise(resolve => server.close(resolve))
  }
  status = 200
  disappear = true
  // On e50de193 a listener could resume a disconnected review from disk alone.
  fs.writeFileSync(listener, JSON.stringify({ pid: process.pid }))
  try {
    for (const command of ['open', 'reopen']) {
      await listen()
      await refused(command)
      assert.equal(server.listening, false)
    }
  } finally {
    fs.rmSync(listener, { force: true })
    if (server.listening) server.close()
  }
  async function checkRestored() {
    const page = await fetch(first.url, { signal: AbortSignal.timeout(3000) })
    assert.equal(page.status, 200)
    assert.equal(page.url, first.url)
    assert.equal((await (await fetch(origin + '/health')).json()).state_id, JSON.parse(health).state_id)
  }
  for (const withListener of [false, true]) {
    await listen()
    if (withListener) fs.writeFileSync(listener, JSON.stringify({ pid: process.pid }))
    const timer = setInterval(() => {
      if (fs.existsSync(pause)) fs.rmSync(listener, { force: true })
    }, 20)
    try {
      await refused('close')
      assert.equal(server.listening, false)
      assert.equal(fs.existsSync(listener), withListener)
      await checkRestored()
    } finally {
      clearInterval(timer)
      fs.rmSync(listener, { force: true })
      fs.rmSync(pause, { force: true })
      if (server.listening) server.close()
    }
    assert.equal(workshop('close').ended, true)
    fs.writeFileSync(dir + '/state.json', saved)
  }
  const guidance = /pause DIR.*receipt stays pending.*check the conversation.*retry.*missing.*next DIR.*already visible.*duplicate replies/i
  function checkReply(message, outcome) {
    assert.match(message, guidance)
    assert.doesNotMatch(message, /Review updated\./)
    if (outcome === 'ended')
      assert.match(message, /review ended.*pause DIR.*reopen DIR only at the operator.s request.*next DIR/i)
    else if (outcome === 'missing' || outcome === 'absent')
      assert.match(message, /no active .*session.*pause DIR.*open DIR to resume.*next DIR/i)
  }
  disappear = false
  partial = true
  await listen()
  try {
    for (afterReply of ['missing', 'absent', 'ended']) {
      for (const state of [saved, pending]) {
        fs.writeFileSync(dir + '/state.json', state)
        for (const command of state === pending ? ['next', 'resolve'] : ['next']) {
          if (command === 'resolve') fs.writeFileSync(listener, JSON.stringify({ pid: process.pid }))
          const args = command === 'next' ? ['1'] : []
          await assert.rejects(promisify(execFile)(process.execPath, [launcher, command, dir, ...args]), error => {
            assert.equal(error.code, 1)
            assert.match(error.stderr, afterReply === 'ended' ? /review ended.*reopen/i : /no active .*session.*open DIR/i)
            if (state === pending) checkReply(error.stderr, afterReply)
            else assert.doesNotMatch(error.stderr, /receipt|pause DIR|duplicate/i)
            return true
          })
          assert.deepEqual(requests.splice(0), [state === pending
            ? ['POST', reply, true]
            : ['GET', '/api/poll', true]])
          assert.deepEqual(fs.readFileSync(dir + '/state.json'), state)
          if (command === 'resolve') fs.unlinkSync(listener)
        }
      }
    }
  } finally {
    fs.rmSync(listener, { force: true })
    await new Promise(resolve => server.close(resolve))
    fs.writeFileSync(dir + '/state.json', saved)
  }
  for (const command of ['next', 'exchange']) await refused(command, [], /open DIR.*retry/i)
  fs.writeFileSync(dir + '/state.json', pending)
  for (const command of ['next', 'exchange']) await refused(command, [], /open DIR.*check the conversation.*retry/i)
  assert.equal(workshop('open').url, first.url)
  assert.equal(JSON.parse(fs.readFileSync(dir + '/state.json')).receipt, 'Review updated.')
  const resumed = fs.readFileSync(dir + '/state.json')
  const browser = await chromium.launch({ executablePath: process.env.CHROME })
  try {
    const page = await browser.newPage()
    await page.goto(first.url)
    const frame = page.frameLocator('#artifact')
    await frame.getByRole('button', { name: 'Edit brief', exact: true }).first().click()
    await frame.locator('.ProseMirror').press('End')
    await page.keyboard.insertText(' Unsaved change.')
    try {
      for (afterReply of ['missing', 'absent', 'ended', 'live', 'busy', 'free']) {
        identity = health
        if (!server.listening) await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
        const editorPort = server.address().port
        const redirected = Buffer.from(JSON.stringify({
          ...JSON.parse(resumed), port: editorPort, url: first.url.replace(':' + port + '/', ':' + editorPort + '/'),
        }))
        fs.writeFileSync(dir + '/state.json', redirected)
        const saving = page.waitForResponse(response => response.url() === endpoint + '/brief', { timeout: 15000 })
        await frame.getByRole('button', { name: 'Save draft', exact: true }).click()
        const response = await saving
        assert.equal(response.status(), 409)
        const { error } = await response.json()
        const prefix = { live: /unconfirmed.*pause DIR/i, busy: /port is free.*open DIR/i, free: /open DIR to resume/i }[afterReply]
        if (prefix) assert.match(error, prefix)
        checkReply(error, afterReply)
        assert.ok(error.endsWith('duplicate replies.'))
        await frame.getByRole('alert').filter({ hasText: error }).waitFor()
        assert.deepEqual(requests.splice(0), [['POST', reply, true]])
        assert.deepEqual(fs.readFileSync(dir + '/state.json'), redirected)
      }
    } finally {
      fs.writeFileSync(dir + '/state.json', resumed)
      if (server.listening) await new Promise(resolve => server.close(resolve))
    }
    const foreignReceipt = Buffer.from(JSON.stringify({ ...JSON.parse(resumed), workspace: crypto.randomUUID(), key: crypto.randomUUID() }))
    fs.writeFileSync(dir + '/state.json', foreignReceipt)
    try {
      const response = await fetch(endpoint + '/brief', {
        method: 'POST', headers: { origin, 'content-type': 'application/json' },
        body: JSON.stringify({ action: 'save', key: first.key, brief: 'Local edit', notes: [] }),
      })
      assert.equal(response.status, 409)
      assert.match((await response.json()).error, /review changed/i)
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), foreignReceipt)
    } finally {
      fs.writeFileSync(dir + '/state.json', resumed)
    }
    const conversation = page.locator('#chatLog')
    await page.locator('#chatInput').waitFor()
    assert.equal(workshop('next', '1').event, 'waiting')
    await conversation.getByText('Review updated.', { exact: true }).waitFor()
    assert.equal((await conversation.innerText()).split('Review updated.').length - 1, 1)
  } finally {
    await browser.close()
  }
  assert.equal(JSON.parse(fs.readFileSync(dir + '/state.json')).receipt, undefined)
  assert.equal(workshop('close').ended, true)
  assert.equal(workshop('close').ended, true)
  assert.equal(fs.existsSync(pause), false)

  fs.copyFileSync(process.execPath, path.join(temp, process.platform === 'win32' ? 'grok.exe' : 'grok'))
  const stateFile = dir + '/state.json'
  function install(state) {
    fs.writeFileSync(stateFile + '.fixture', JSON.stringify(state))
    fs.renameSync(stateFile + '.fixture', stateFile)
  }
  const release = pathToFileURL(path.join(temp, 'claim-release.mjs'))
  fs.writeFileSync(release, `
    import fs from 'node:fs'
    const { linkSync, renameSync } = fs
    fs.linkSync = (from, to) => {
      if (to === ${JSON.stringify(dir + '/listener.json')}) throw Error('Interrupted reservation')
      linkSync(from, to)
    }
    fs.renameSync = (from, to) => {
      renameSync(from, to)
      if (from.endsWith('/' + process.env.CLAIM) && to.startsWith(from + '.')) process.exit(17)
    }
  `)
  for (const CLAIM of ['site-owner.new', 'old/listener.json']) {
    for (const command of ['open', 'reopen', 'close']) {
      workshop('reopen')
      const flags = CLAIM === 'site-owner.new' ? [] : ['--harness', 'grok']
      assert.throws(() => execFileSync(process.execPath, ['--import', release.href, launcher, 'reopen', dir, ...flags], {
        env: { ...process.env, CLAIM, PATH: temp, HOME: temp, XDG_CACHE_HOME: process.env.XDG_CACHE_HOME || path.join(os.homedir(), '.cache') },
        timeout: 20000, stdio: 'pipe',
      }), error => error.status === 17)
      const staging = path.join(dir, fs.readdirSync(dir).find(name => name.startsWith('resume-')))
      const folder = path.dirname(path.join(staging, CLAIM))
      const name = fs.readdirSync(folder).find(name => name.startsWith(path.basename(CLAIM) + '.'))
      const claimed = path.join(folder, name)
      if (command === 'reopen') {
        fs.unlinkSync(claimed)
        fs.writeFileSync(claimed, 'Independent replacement', { flag: 'wx' })
      }
      const bytes = fs.readFileSync(claimed)
      const ino = fs.statSync(claimed).ino
      const result = workshop(command)
      if (command === 'close') assert.equal(result.ended, true)
      else assert.equal(result.url, first.url)
      const displaced = path.join(dir, fs.readdirSync(dir).find(file => file.startsWith(name + '.displaced-')))
      assert.equal(fs.statSync(displaced).ino, ino)
      assert.deepEqual(fs.readFileSync(displaced), bytes)
      assert.equal(fs.existsSync(staging), false)
    }
  }
  const foreign = pathToFileURL(path.join(temp, 'foreign-close.mjs'))
  fs.writeFileSync(foreign, `
    import fs from 'node:fs'
    const rename = fs.renameSync
    fs.renameSync = (from, to) => {
      if (from === ${JSON.stringify(stateFile)}) {
        const state = JSON.parse(fs.readFileSync(from))
        const conflict = process.env.CONFLICT
        if (!conflict) state.workspace = crypto.randomUUID()
        if (conflict?.startsWith('notes-')) state.notes = {}
        if (conflict === 'incomplete') delete state.rounds
        if (conflict === 'base' || conflict === 'draft') state[conflict] = { title: 'Partial' }
        if (conflict?.startsWith('nested-')) {
          const model = structuredClone(state.base)
          model.questions.push({ id: 'Q2', prompt: 'Continue?', recommendation: 'Yes', why: 'Confirm the change', when: '' })
          state[conflict.slice(7)] = model
        }
        if (conflict === 'module') state.base.experiments = [{ id: 'Unavailable', key: '0'.repeat(64) }]
        if (conflict === 'invalid') state.base.experiments = [null]
        if (process.env.LIVE) delete state.receipt
        state.key = crypto.randomUUID()
        state.sequence += Number(process.env.ADVANCE)
        const bytes = conflict === 'truncated' ? '{' : JSON.stringify(state)
        fs.writeFileSync(from + '.foreign', bytes)
        fs.writeFileSync(from + '.other', bytes)
        rename(from + '.other', from)
        if (conflict === 'unreadable') {
          const read = fs.readFileSync
          fs.readFileSync = (file, ...args) => {
            if (file === from) throw Object.assign(Error('Cannot read state'), { code: 'EACCES' })
            return read(file, ...args)
          }
        }
      }
      rename(from, to)
    }
  `)
  for (const ADVANCE of ['0', '1']) {
    workshop('reopen')
    fs.writeFileSync(listener, JSON.stringify({ pid: process.pid, harness: 'grok' }))
    const activeListener = workshop('status').listener
    assert.ok(activeListener)
    const before = JSON.parse(fs.readFileSync(stateFile))
    const snapshot = fs.readFileSync(dir + '/site/snapshot.json')
    assert.throws(() => execFileSync(process.execPath, ['--import', foreign.href, launcher, 'close', dir], {
      env: { ...process.env, ADVANCE }, stdio: 'pipe', timeout: 15000,
    }), /review changed.*retry/i)
    const other = JSON.parse(fs.readFileSync(stateFile))
    assert.notEqual(other.workspace, before.workspace)
    assert.equal(other.sequence, before.sequence + Number(ADVANCE))
    assert.equal(other.url, before.url)
    assert.equal(other.port, before.port)
    const restored = await fetch(first.url, { signal: AbortSignal.timeout(3000) })
    assert.equal(restored.status, 200)
    assert.equal(restored.url, first.url)
    assert.deepEqual(workshop('status').listener, activeListener)
    assert.deepEqual(fs.readFileSync(stateFile), fs.readFileSync(stateFile + '.foreign'))
    fs.unlinkSync(listener)
    fs.unlinkSync(stateFile + '.foreign')
    assert.deepEqual(fs.readFileSync(dir + '/site/snapshot.json'), snapshot)
    install(before)
  }
  const lateFeedback = pathToFileURL(path.join(temp, 'late-feedback.mjs'))
  fs.writeFileSync(lateFeedback, `
    import fs from 'node:fs'
    const { openSync, linkSync, renameSync } = fs
    function restore() {
      fs.writeFileSync(process.env.BATCH, process.env.HELD, { flag: 'wx' })
    }
    fs.renameSync = (from, to) => {
      renameSync(from, to)
      if (process.env.INSTALL && from === ${JSON.stringify(stateFile)}) restore()
    }
    fs.openSync = (name, ...args) => {
      const fd = openSync(name, ...args)
      if (!process.env.INSTALL && String(name).startsWith(${JSON.stringify(stateFile + '.new-')}) && args[0] === 'wx') restore()
      return fd
    }
    fs.linkSync = (from, to) => {
      linkSync(from, to)
      if (!process.env.INSTALL && to.endsWith('/current')) restore()
    }
  `)
  async function restoreDuring(command, duringInstall = false) {
    const before = fs.readFileSync(stateFile)
    const { rounds, key } = JSON.parse(before)
    const batch = path.join(dir, 'feedback-' + (rounds.length + 1) + '.json')
    const held = JSON.stringify([{ uid: 'held', tag: 'message', prompt: 'Held question' }])
    const proposal = path.join(temp, 'late-proposal.json')
    fs.writeFileSync(proposal, JSON.stringify({ key, changes: [['/title', 'Updated title']], reply: 'Updated.' }))
    const args = command === 'close' ? [] : [proposal]
    try {
      assert.throws(() => execFileSync(process.execPath, ['--import', lateFeedback.href, launcher, command, dir, ...args], {
        env: { ...process.env, BATCH: batch, HELD: held, INSTALL: duringInstall ? '1' : '' }, stdio: 'pipe', timeout: 15000,
      }), duringInstall ? /review changed.*state\.json/i : /pending feedback/i)
      assert.deepEqual(fs.readFileSync(stateFile), before)
      assert.equal(fs.readFileSync(batch, 'utf8'), held)
      const [page] = await once(get(first.url, { agent: false, signal: AbortSignal.timeout(3000) }), 'response')
      page.resume()
      assert.equal(page.statusCode, 200)
      if (duringInstall && command === 'revise') {
        const staged = fs.readdirSync(dir).find(name => name.startsWith('resume-'))
        assert.deepEqual(fs.readFileSync(path.join(dir, staged, 'original/state.json')), before)
      }
      if (command === 'close') await stillListening(before)
    } finally {
      fs.rmSync(batch, { force: true })
    }
    if (duringInstall && command === 'revise') assert.equal(workshop('open').url, first.url)
  }
  await restoreDuring('revise')
  await restoreDuring('revise', true)
  const current = JSON.parse(fs.readFileSync(stateFile))
  install({ ...current, workspace: undefined })
  const prefix = dir + '/feedback-' + (JSON.parse(fs.readFileSync(stateFile)).rounds.length + 1) + '.json.new.'
  const malformed = prefix + '0'.repeat(36)
  const directory = prefix + crypto.randomUUID()
  const link = prefix + crypto.randomUUID()
  fs.writeFileSync(malformed, 'Independent file')
  fs.mkdirSync(directory)
  fs.symlinkSync(malformed, link)
  assert.equal(workshop('close').ended, true)
  assert.equal(fs.readFileSync(malformed, 'utf8'), 'Independent file')
  assert.ok(fs.statSync(directory).isDirectory())
  assert.equal(fs.readlinkSync(link), malformed)
  fs.unlinkSync(link)
  fs.rmdirSync(directory)
  fs.unlinkSync(malformed)
  install({ ...JSON.parse(fs.readFileSync(stateFile)), workspace: current.workspace })
  install({ ...JSON.parse(fs.readFileSync(stateFile)), receipt: 'Unconfirmed fixture reply' })
  const cacheRoot = process.env.XDG_CACHE_HOME || path.join(os.homedir(), '.cache')
  const startListener = () => JSON.parse(execFileSync(process.execPath, [launcher, 'reopen', dir, '--harness', 'grok'], {
    env: { ...process.env, PATH: temp, HOME: temp, XDG_CACHE_HOME: cacheRoot }, timeout: 20000,
  }))
  const interruptReservation = pathToFileURL(path.join(temp, 'interrupt-reservation.mjs'))
  fs.writeFileSync(interruptReservation, `
    import fs from 'node:fs'
    const link = fs.linkSync
    fs.linkSync = (from, to) => {
      if (to === ${JSON.stringify(dir + '/listener.json')}) process.exit(17)
      return link(from, to)
    }
  `)
  assert.throws(() => execFileSync(process.execPath, ['--import', interruptReservation.href, launcher, 'reopen', dir, '--harness', 'grok'], {
    env: { ...process.env, PATH: temp, HOME: temp, XDG_CACHE_HOME: cacheRoot }, timeout: 20000,
  }), error => error.status === 17)
  const staging = fs.readdirSync(dir).find(name => name.startsWith('resume-'))
  const reservation = fs.readFileSync(path.join(dir, staging, 'old/listener.json'))
  assert.equal(fs.existsSync(dir + '/listener.json'), false)
  assert.equal(workshop('close').ended, true)
  const abandoned = fs.readdirSync(dir).find(name => name.startsWith('.cleanup-'))
  const retained = path.join(dir, abandoned, 'old/listener.json')
  assert.deepEqual(fs.readFileSync(retained), reservation)
  assert.equal(workshop('close').ended, true)
  assert.deepEqual(fs.readFileSync(retained), reservation)
  fs.unlinkSync(retained)
  const active = startListener()
  assert.equal(active.url, first.url)
  const waiting = JSON.parse(fs.readFileSync(stateFile))
  const polling = { ...waiting, receipt: undefined }
  const lost = pathToFileURL(path.join(temp, 'lost-confirmation.mjs'))
  async function recoverMissingPage(listening) {
    const file = dir + '/site/index.html'
    const before = fs.readFileSync(stateFile)
    const snapshot = JSON.parse(fs.readFileSync(dir + '/site/snapshot.json'))
    const blocked = stateFile + '.blocked'
    const block = new URL('./publication-fault.mjs', import.meta.url)
    const snapshotFile = dir + '/site/snapshot.json'
    for (const missing of [file, snapshotFile]) for (const fault of [lost, block]) {
      const pageBytes = fs.readFileSync(file)
      fs.unlinkSync(missing)
      if (fault === block) fs.mkdirSync(blocked)
      try {
        const expected = fault === block ? /cannot rename.*state.json/i : /editor disconnected.*retry/i
        await assert.rejects(promisify(execFile)(process.execPath, ['--import', fault.href, launcher, 'close', dir],
          { timeout: 15000 }), error => error.code === 1 && expected.test(error.stderr))
        const page = await fetch(first.url, { signal: AbortSignal.timeout(3000) })
        assert.equal(page.status, 200)
        assert.equal(page.url, first.url)
        assert.equal((await (await fetch(origin + '/health')).json()).state_id, JSON.parse(health).state_id)
        const payload = JSON.parse(fs.readFileSync(file, 'utf8').split('id="payload">')[1].split('</script>')[0])
        assert.equal(payload.sequence, JSON.parse(before).sequence)
        assert.equal(payload.key, JSON.parse(before).key)
        assert.deepEqual(payload.base, snapshot.base)
        assert.deepEqual(payload.draft, snapshot.draft)
        if (missing === snapshotFile) assert.deepEqual(fs.readFileSync(file), pageBytes)
        const restored = JSON.parse(fs.readFileSync(snapshotFile))
        for (const field of ['key', 'sequence', 'workspace']) assert.equal(restored[field], JSON.parse(before)[field])
        assert.deepEqual(fs.readFileSync(stateFile), before)
        if (listening) await stillListening(before)
        else assert.equal(workshop('status').listener, null)
      } finally {
        if (fault === block) fs.rmdirSync(blocked)
      }
    }
  }
  async function heartbeat() {
    const stamp = fs.statSync(listener).mtimeMs
    for (let n = 0; n < 60 && fs.statSync(listener).mtimeMs === stamp; n++) await delay(50)
    assert.ok(fs.statSync(listener).mtimeMs > stamp)
  }
  async function stillListening(before) {
    await heartbeat()
    assert.deepEqual(workshop('status').listener, active.listener)
    assert.deepEqual(fs.readFileSync(stateFile), before)
    assert.equal(fs.existsSync(pause), false)
  }
  try {
    await restoreDuring('close')
    await restoreDuring('close', true)
    for (const CONFLICT of ['truncated', 'incomplete', 'module', 'invalid', 'unreadable', 'older', 'base', 'draft', 'nested-base', 'nested-draft', 'notes-index.html', 'notes-snapshot.json']) {
      const snapshot = fs.readFileSync(dir + '/site/snapshot.json')
      const page = fs.readFileSync(dir + '/site/index.html')
      if (CONFLICT.startsWith('notes-')) fs.unlinkSync(dir + '/site/' + CONFLICT.slice(6))
      if (CONFLICT === 'base' || CONFLICT === 'draft' || CONFLICT.startsWith('nested-')) fs.unlinkSync(dir + '/site/index.html')
      try {
        assert.throws(() => execFileSync(process.execPath, ['--import', foreign.href, launcher, 'close', dir], {
          env: { ...process.env, CONFLICT, ADVANCE: CONFLICT === 'older' ? '-1' : '0', LIVE: '1' },
          stdio: 'pipe', timeout: 15000,
        }), /review changed.*retry/i)
        if (CONFLICT === 'older' || CONFLICT.startsWith('nested-'))
          for (const cmd of ['open', 'reopen']) assert.throws(() => workshop(cmd), /review changed/i)
        await heartbeat()
        assert.equal((await fetch(first.url)).status, 200)
        assert.deepEqual(fs.readFileSync(stateFile), fs.readFileSync(stateFile + '.foreign'))
        assert.deepEqual(fs.readFileSync(dir + '/site/snapshot.json'), snapshot)
        assert.deepEqual(fs.readFileSync(dir + '/site/index.html'), page)
      } finally {
        install(waiting)
      }
      assert.deepEqual(workshop('open').listener, active.listener)
    }
    assert.throws(() => execFileSync(process.execPath, ['--import', foreign.href, launcher, 'close', dir], {
      env: { ...process.env, ADVANCE: '1', LIVE: '1' }, stdio: 'pipe', timeout: 15000,
    }), /review changed.*retry/i)
    const batch = dir + '/feedback-' + (waiting.rounds.length + 1) + '.json'
    fs.writeFileSync(batch, JSON.stringify([{ uid: 'held', tag: 'message', prompt: 'Held question' }]), { flag: 'wx' })
    try {
      for (const cmd of ['open', 'reopen']) assert.throws(() => workshop(cmd), /review changed/i)
      await stillListening(fs.readFileSync(stateFile + '.foreign'))
      assert.equal((await fetch(first.url)).status, 200)
    } finally {
      fs.rmSync(batch, { force: true })
      install(waiting)
    }
    assert.deepEqual(workshop('open').listener, active.listener)
    stopFixture(cache, dir + '/runtime', port)
    afterReply = undefined
    identity = health
    for (const publication of [false, true]) {
      await listen()
      const held = new Promise(resolve => { holdPoll = resolve })
      install(polling)
      const before = fs.readFileSync(stateFile)
      const socket = await Promise.race([held, delay(3000).then(() => null)])
      assert.ok(socket)
      assert.deepEqual(requests.splice(0), [['GET', '/api/poll', true]])
      let staging
      if (publication) {
        staging = fs.mkdtempSync(fs.realpathSync(dir) + '/resume-')
        const stat = fs.lstatSync(staging, { bigint: true })
        fs.writeFileSync(staging + '/preparing', JSON.stringify([staging, String(stat.dev), String(stat.ino)]))
      }
      disappear = true
      const closing = refused('close')
      try {
        for (let n = 0; n < 60 && server.listening; n++) await delay(50)
        assert.equal(server.listening, false)
        assert.equal(fs.existsSync(dir + '/session.lock'), true)
      } finally {
        holdPoll = undefined
        disappear = false
        socket.destroy()
        await closing
      }
      await checkRestored()
      await stillListening(before)
      install(waiting)
      if (staging) {
        assert.ok(fs.existsSync(staging + '/preparing'))
        fs.rmSync(staging, { recursive: true })
      }
      stopFixture(cache, dir + '/runtime', port)
    }
    await listen()
    install(polling)
    const before = fs.readFileSync(stateFile)
    for (let n = 0; n < 60 && requests.length < 2; n++) await delay(50)
    assert.ok(requests.length >= 2)
    await stillListening(before)
    for (const request of requests.splice(0)) assert.deepEqual(request, ['GET', '/api/poll', true])
    identity = JSON.stringify({ ...JSON.parse(health), state_id: 'other' })
    const start = probes
    await stillListening(before)
    for (let n = 0; n < 60 && probes < start + 2; n++) await delay(50)
    assert.ok(probes >= start + 2)
    for (const request of requests.splice(0)) assert.deepEqual(request, ['GET', '/api/poll', true])
    status = 404
    const initial = probes
    for (let n = 0; n < 60 && probes < initial + 2; n++) await delay(50)
    assert.ok(probes >= initial + 2)
    await stillListening(before)
    assert.deepEqual(requests, [])
    status = 200
    for (const command of ['open', 'reopen', 'close']) await refused(command, [], /port is free/i)
    await stillListening(before)
    for (const name of ['request.json', 'pending.json']) {
      const entry = dir + '/' + name
      fs.mkdirSync(entry)
      fs.writeFileSync(entry + '/other', 'Independent entry')
      install({ ...polling, pending: { key: polling.key, feedback: [{ prompt: 'Saved feedback' }], model: polling.base } })
      const savedFeedback = fs.readFileSync(stateFile)
      await stillListening(savedFeedback)
      const result = workshop('status')
      assert.ok(result.warning.includes(name))
      assert.match(result.warning, /exchange conflict.*retry exchange/i)
      assert.equal(result.pending[0].prompt, 'Saved feedback')
      assert.equal(fs.readFileSync(entry + '/other', 'utf8'), 'Independent entry')
      install(waiting)
      fs.rmSync(entry, { recursive: true })
    }
    install({ ...polling, pending: { key: polling.key, feedback: [{ uid: 'one', tag: 'message', prompt: 'Saved feedback' }] } })
    await stillListening(fs.readFileSync(stateFile))
    assert.equal(workshop('status').pending[0].prompt, 'Saved feedback')
    for (const name of ['request.json', 'pending.json', 'request.json.new', 'pending.json.new'])
      assert.equal(fs.existsSync(dir + '/' + name), false)
    install({ ...waiting, pending: { key: waiting.key, feedback: [] } })
    const feedback = fs.readFileSync(stateFile)
    for (let n = 0; n < 60 && fs.existsSync(dir + '/session.lock'); n++) await delay(50)
    assert.equal(fs.existsSync(dir + '/session.lock'), false)
    assert.deepEqual(requests, [])
    identity = health
    await assert.rejects(promisify(execFile)(process.execPath, [launcher, 'close', dir], { timeout: 15000 }),
      error => error.code === 1 && /Pending feedback. Reply before closing./.test(error.stderr))
    await stillListening(feedback)
    install(waiting)
    const unconfirmed = fs.readFileSync(stateFile)
    await refused('close', [['POST', '/shutdown', true]], /disconnected/i)
    await stillListening(unconfirmed)
    for (const lag of [0, 350]) {
      if (lag) await listen()
      const accepted = new Promise(resolve => { holdShutdown = resolve })
      const closing = refused('close', [['POST', '/shutdown', true]], /disconnected/i)
      const socket = await Promise.race([accepted, closing])
      try {
        assert.equal(workshop('status').ended, false)
        assert.deepEqual(fs.readFileSync(stateFile), unconfirmed)
        assert.equal(workshop('watch', '1').event, 'waiting')
        assert.equal(execFileSync(process.execPath, [launcher, 'signal', dir, '1'], { encoding: 'utf8' }), '')
      } finally {
        holdShutdown = undefined
        const before = probes
        if (lag) setTimeout(() => server.close(), lag)
        else server.close()
        socket.destroy()
        await closing
        if (lag) assert.ok(probes > before)
        assert.equal(server.listening, false)
      }
      const restored = await fetch(first.url, { signal: AbortSignal.timeout(3000) })
      assert.equal(restored.status, 200)
      assert.equal(restored.url, first.url)
      assert.equal((await (await fetch(origin + '/health')).json()).state_id, JSON.parse(health).state_id)
      await stillListening(unconfirmed)
      stopFixture(cache, dir + '/runtime', port)
    }
    const recovered = workshop('open')
    assert.equal(recovered.url, first.url)
    assert.deepEqual(recovered.listener, active.listener)
    assert.match(recovered.replyPending, /pause DIR.*check the conversation.*duplicate/i)
    assert.doesNotMatch(JSON.stringify(recovered), /Unconfirmed fixture reply/)
    const openState = fs.readFileSync(stateFile)
    const openPage = fs.readFileSync(dir + '/site/index.html')
    const openSnapshot = fs.readFileSync(dir + '/site/snapshot.json')
    const retainedBatch = path.join(dir, 'feedback-' + (JSON.parse(openState).rounds.length + 1) + '.json.new')
    fs.writeFileSync(retainedBatch, JSON.stringify([{ uid: 'held', tag: 'message', prompt: 'Held question' }]), { flag: 'wx' })
    try {
      assert.throws(() => workshop('close'), /pending feedback.*pause DIR.*json.new/i)
      await stillListening(openState)
      assert.equal(JSON.parse(fs.readFileSync(retainedBatch))[0].prompt, 'Held question')
    } finally {
      fs.unlinkSync(retainedBatch)
    }
    fs.writeFileSync(lost, `
      import children from 'node:child_process'
      import http from 'node:http'
      import { syncBuiltinESMExports } from 'node:module'
      const execute = children.execFileSync
      children.execFileSync = (file, args, options) => {
        if (args[1] === 'stop') options.env.NODE_OPTIONS = '--import=' + import.meta.url
        return execute(file, args, options)
      }
      const request = http.request
      http.request = (url, options, receive) => request(url, options, response => {
        if (String(url).endsWith('/shutdown') && response.statusCode === 200) process.exit(74)
        receive(response)
      })
      syncBuiltinESMExports()
    `)
    await assert.rejects(promisify(execFile)(process.execPath, ['--import', lost.href, launcher, 'close', dir],
      { timeout: 15000 }), error => error.code === 1 && /editor disconnected.*retry/i.test(error.stderr))
    await stillListening(openState)
    assert.equal((await fetch(first.url, { signal: AbortSignal.timeout(3000) })).status, 200)
    assert.equal((await (await fetch(origin + '/health')).json()).state_id, JSON.parse(health).state_id)
    for (const name of ['index.html', 'snapshot.json']) {
      const missing = dir + '/site/' + name
      const original = fs.readFileSync(missing)
      fs.unlinkSync(missing)
      install({ ...JSON.parse(openState), notes: {} })
      const malformed = fs.readFileSync(stateFile)
      fs.mkdirSync(stateFile + '.blocked')
      try {
        const block = new URL('./publication-fault.mjs', import.meta.url)
        await assert.rejects(promisify(execFile)(process.execPath, ['--import', block.href, launcher, 'close', dir],
          { timeout: 15000 }), error => error.code === 1 && /notes/i.test(error.stderr))
        assert.equal((await fetch(first.url)).status, 200)
        assert.equal(fs.existsSync(missing), false)
        await stillListening(malformed)
      } finally {
        fs.rmdirSync(stateFile + '.blocked')
        fs.writeFileSync(stateFile, openState)
        fs.writeFileSync(missing, original)
      }
    }
    await recoverMissingPage(true)
    const next = polling.rounds.length + 1
    const recoveredBatch = path.join(dir, 'feedback-' + next + '.json')
    fs.writeFileSync(recoveredBatch, JSON.stringify([{ uid: 'restored', tag: 'layout-warnings', prompt: 'Layout' }]), { flag: 'wx' })
    install({ ...JSON.parse(openState), receipt: undefined })
    let processed
    for (let n = 0; n < 60; n++) {
      try {
        const saved = JSON.parse(fs.readFileSync(stateFile))
        if (saved.rounds.length === next && !saved.receipt) {
          processed = saved
          break
        }
      } catch (error) {
        if (error.code !== 'ENOENT') throw error
      }
      await delay(50)
    }
    processed ??= JSON.parse(fs.readFileSync(stateFile))
    assert.equal(processed.rounds.length, next)
    assert.equal(processed.rounds[next - 1].summary, 'Layout diagnostics stay in the local workshop.')
    assert.equal(processed.receipt, undefined)
    assert.deepEqual(workshop('status').listener, active.listener)
    fs.writeFileSync(dir + '/site/index.html', openPage)
    fs.writeFileSync(dir + '/site/snapshot.json', openSnapshot)
    fs.writeFileSync(stateFile, openState)
    fs.unlinkSync(recoveredBatch)
    fs.unlinkSync(path.join(dir, 'r' + next + '.json'))
    fs.mkdirSync(stateFile + '.new')
    try {
      await assert.rejects(promisify(execFile)(process.execPath, [launcher, 'close', dir], { timeout: 15000 }),
        error => error.code === 1 && /state\.json\.new/.test(error.stderr))
      await stillListening(openState)
      const page = await fetch(first.url, { signal: AbortSignal.timeout(3000) })
      assert.equal(page.status, 200)
      assert.equal(page.url, first.url)
      assert.equal((await (await fetch(origin + '/health')).json()).state_id, JSON.parse(health).state_id)
    } finally {
      fs.rmdirSync(stateFile + '.new')
    }
    fs.mkdirSync(stateFile + '.blocked')
    try {
      const block = new URL('./publication-fault.mjs', import.meta.url)
      await assert.rejects(promisify(execFile)(process.execPath, ['--import', block.href, launcher, 'close', dir],
        { timeout: 15000 }), error => error.code === 1 && /cannot rename.*state.json/i.test(error.stderr))
      const page = await fetch(first.url, { signal: AbortSignal.timeout(3000) })
      assert.equal(page.status, 200)
      assert.equal(page.url, first.url)
      await stillListening(openState)
    } finally {
      fs.rmdirSync(stateFile + '.blocked')
    }
    fs.writeFileSync(stateFile + '.new', 'Unrelated save')
    try {
      await assert.rejects(promisify(execFile)(process.execPath, [launcher, 'close', dir], { timeout: 15000 }),
        error => error.code === 1 && /state\.json\.new/.test(error.stderr))
      assert.equal(fs.readFileSync(stateFile + '.new', 'utf8'), 'Unrelated save')
      await stillListening(openState)
    } finally {
      fs.unlinkSync(stateFile + '.new')
    }
    const block = new URL('./publication-fault.mjs', import.meta.url)
    fs.mkdirSync(stateFile + '.rollback-blocked')
    try {
      await assert.rejects(promisify(execFile)(process.execPath, ['--import', block.href, launcher, 'close', dir],
        { timeout: 15000 }), error => error.code === 1 && /review changed.*retry/i.test(error.stderr))
      assert.equal(fs.readFileSync(stateFile + '.attempts', 'utf8'), 'install restore ')
      assert.equal(fs.existsSync(stateFile), false)
      const stamp = fs.statSync(listener).mtimeMs
      for (let n = 0; n < 60 && fs.statSync(listener).mtimeMs === stamp; n++) await delay(50)
      assert.ok(fs.statSync(listener).mtimeMs > stamp)
      assert.deepEqual(workshop('status').listener, active.listener)
      assert.equal((await fetch(first.url, { signal: AbortSignal.timeout(3000) })).status, 200)
      await assert.rejects(promisify(execFile)(process.execPath, ['--import', block.href, launcher, 'open', dir],
        { timeout: 15000 }), error => error.code === 1 && /cannot install/i.test(error.stderr))
      assert.deepEqual(workshop('status').listener, active.listener)
      assert.equal(fs.existsSync(stateFile), false)
    } finally {
      fs.rmdirSync(stateFile + '.rollback-blocked')
    }
    assert.deepEqual(workshop('open').listener, active.listener)
    await stillListening(openState)
    const incoming = pathToFileURL(path.join(temp, 'incoming-close.mjs'))
    fs.writeFileSync(incoming, `
      import fs from 'node:fs'
      import path from 'node:path'
      const { renameSync, linkSync } = fs
      const state = ${JSON.stringify(stateFile)}
      fs.renameSync = (from, to) => {
        renameSync(from, to)
        if (from === state && process.env.PHASE === 'displace') {
          const dir = path.dirname(state)
          const temp = fs.readdirSync(dir).find(name => name.startsWith('state.json.new-'))
          fs.appendFileSync(path.join(dir, temp), ' ')
        }
      }
      fs.linkSync = (from, to) => {
        linkSync(from, to)
        if (to === state && from.startsWith(state + '.new-') && process.env.PHASE === 'install') fs.appendFileSync(state, ' ')
      }
    `)
    for (const PHASE of ['displace', 'install']) {
      await assert.rejects(promisify(execFile)(process.execPath, ['--import', incoming.href, launcher, 'close', dir],
        { env: { ...process.env, PHASE }, timeout: 15000 }), error => error.code === 1 && /review changed.*retry/i.test(error.stderr))
      await stillListening(openState)
      assert.equal((await fetch(first.url, { signal: AbortSignal.timeout(3000) })).status, 200)
      const temp = path.join(dir, fs.readdirSync(dir).find(name => name.startsWith('state.json.new-')))
      const edit = fs.readFileSync(temp, 'utf8')
      assert.ok(edit.endsWith(' '))
      assert.equal(JSON.parse(edit).ended, true)
      fs.unlinkSync(temp)
    }
    const revisedKey = crypto.randomUUID()
    const edit = pathToFileURL(path.join(temp, 'edit-on-close.mjs'))
    fs.writeFileSync(edit, `
      import fs from 'node:fs'
      const rename = fs.renameSync
      fs.renameSync = (from, to) => {
        const file = ${JSON.stringify(stateFile)}
        if (from === file || from === file + '.new') {
          if (process.env.REPLACE) {
            const saved = fs.readFileSync(file, 'utf8')
            fs.writeFileSync(file + '.other', process.env.REPLACE === 'revision'
              ? JSON.stringify({ ...JSON.parse(saved), key: ${JSON.stringify(revisedKey)} }) : saved + ' ')
            rename(file + '.other', file)
          } else fs.appendFileSync(file, ' ')
        }
        return rename(from, to)
      }
    `)
    for (const REPLACE of ['', '1']) {
      fs.linkSync(stateFile, stateFile + '.earlier')
      await assert.rejects(promisify(execFile)(process.execPath, ['--import', edit.href, launcher, 'close', dir],
        { env: { ...process.env, REPLACE }, timeout: 15000 }), error => error.code === 1 && /review changed.*retry/i.test(error.stderr))
      assert.equal((await fetch(first.url, { signal: AbortSignal.timeout(3000) })).status, 200)
      await stillListening(Buffer.concat([openState, Buffer.from(' ')]))
      if (REPLACE) assert.deepEqual(fs.readFileSync(stateFile + '.earlier'), openState)
      fs.unlinkSync(stateFile + '.earlier')
      fs.writeFileSync(stateFile, openState)
    }
    const restored = await chromium.launch({ executablePath: process.env.CHROME })
    try {
      const original = await restored.newPage()
      original.setDefaultTimeout(6500)
      await original.goto(first.url)
      const frame = original.frameLocator('#artifact')
      const originalPayload = frame.locator('#payload')
      assert.equal(JSON.parse(await originalPayload.textContent()).key, JSON.parse(openState).key)
      const draft = original.locator('#chatInput')
      await draft.fill('Original unsent text')
      await assert.rejects(promisify(execFile)(process.execPath, ['--import', edit.href, launcher, 'close', dir],
        { env: { ...process.env, REPLACE: 'revision' }, timeout: 15000 }), error => error.code === 1 && /review changed.*retry/i.test(error.stderr))
      const updated = Buffer.from(JSON.stringify({ ...JSON.parse(openState), key: revisedKey }))
      await stillListening(updated)
      assert.equal((await fetch(first.url, { signal: AbortSignal.timeout(3000) })).status, 200)
      assert.equal(workshop('status').key, revisedKey)
      const artifact = await (await originalPayload.elementHandle()).ownerFrame()
      await artifact.waitForFunction(key => JSON.parse(document.querySelector('#payload').textContent).key === key, revisedKey)
      assert.equal(original.url(), first.url)
      assert.equal(await draft.inputValue(), 'Original unsent text')
      const page = await restored.newPage()
      page.setDefaultTimeout(6500)
      await page.goto(first.url)
      const payload = page.frameLocator('#artifact').locator('#payload')
      const chat = page.locator('#chatInput')
      await chat.fill('Unsent draft')
      const snapshot = await (await fetch(first.url.replace('/session/', '/artifact/') + '/snapshot.json',
        { signal: AbortSignal.timeout(3000) })).json()
      assert.equal(snapshot.key, revisedKey)
      assert.equal(snapshot.sequence, JSON.parse(updated).sequence)
      assert.deepEqual(JSON.parse(await originalPayload.textContent()), snapshot)
      const visible = await artifact.locator('body').innerText()
      await artifact.evaluate(() => {
        window.received = []
        window.accepted = 0
        window.addEventListener('message', event => {
          if (event.source === parent && event.data?.type === 'workshop-update' && event.data.testIndex !== undefined)
            window.received.push(event.data.testIndex)
        })
        window.addEventListener('workshop-updated', () => window.accepted++)
      })
      await original.evaluate(async saved => {
        const frame = document.querySelector('#artifact').contentWindow
        const changes = [
          { key: saved.restoredRevision.from, restoredRevision: undefined },
          { key: 'unrelated' },
          { key: 'other', workspace: 'unrelated', restoredRevision: { from: saved.key, to: 'other', sequence: saved.sequence } },
          { key: 'foreign', workspace: 'unrelated', sequence: saved.sequence + 1 },
        ]
        changes.forEach((change, testIndex) => {
          frame.postMessage({ type: 'workshop-update', snapshot: { ...saved, ...change }, testIndex }, '*')
        })
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
      }, snapshot)
      await artifact.waitForFunction(() => window.received.length === 4)
      assert.deepEqual(await artifact.evaluate(() => [window.received, window.accepted]), [[0, 1, 2, 3], 0])
      assert.equal(await artifact.locator('body').innerText(), visible)
      assert.equal(original.url(), first.url)
      assert.equal(await draft.inputValue(), 'Original unsent text')
      assert.deepEqual(JSON.parse(await originalPayload.textContent()), snapshot)
      assert.deepEqual(JSON.parse(await payload.textContent()), snapshot)
      for (const command of ['open', 'reopen']) {
        const reused = workshop(command)
        assert.equal(reused.url, first.url)
        assert.equal(reused.key, revisedKey)
        assert.deepEqual(reused.listener, active.listener)
        assert.deepEqual(fs.readFileSync(stateFile), updated)
        assert.deepEqual(JSON.parse(await payload.textContent()), snapshot)
        assert.equal(await chat.inputValue(), 'Unsent draft')
      }
      await page.close()
      await frame.getByRole('button', { name: 'Edit brief', exact: true }).first().click()
      await frame.locator('.ProseMirror').press('End')
      await original.keyboard.insertText(' Restored edit.')
      install({ ...JSON.parse(updated), receipt: undefined })
      const saving = original.waitForResponse(response => response.url() === endpoint + '/brief', { timeout: 15000 })
      await frame.getByRole('button', { name: 'Save draft', exact: true }).click()
      const response = await saving
      assert.equal(response.request().postDataJSON().key, revisedKey)
      assert.equal(response.status(), 200)
      assert.match(JSON.parse(fs.readFileSync(stateFile)).brief, /Restored edit\./)
      assert.equal(await draft.inputValue(), 'Original unsent text')
      fs.unlinkSync(path.join(dir, 'r' + (JSON.parse(updated).rounds.length + 1) + '.json'))
    } finally {
      await restored.close()
    }
    fs.writeFileSync(stateFile, openState)
    fs.writeFileSync(dir + '/site/index.html', openPage)
    fs.writeFileSync(dir + '/site/snapshot.json', openSnapshot)
    assert.deepEqual(workshop('open').listener, active.listener)
    assert.equal(JSON.parse(fs.readFileSync(dir + '/site/snapshot.json')).key, JSON.parse(openState).key)
    const closed = workshop('close')
    assert.equal(closed.ended, true)
    assert.equal('warning' in closed, false)
    assert.equal(closed.listener, null)
    assert.equal(fs.existsSync(pause), true)
    assert.equal(fs.readFileSync(pause, 'utf8'), String(active.listener.pid))
    assert.equal(JSON.parse(fs.readFileSync(stateFile)).receipt, waiting.receipt)
  } finally {
    if (server.listening) await new Promise(resolve => server.close(resolve))
    if (fs.existsSync(listener)) workshop('pause')
  }
  const lateClose = pathToFileURL(path.join(temp, 'late-close.mjs'))
  fs.writeFileSync(lateClose, `
    import fs from 'node:fs'
    if (process.env.PORTABLE) fs.symlinkSync = () => {
      throw Object.assign(Error('Link creation denied'), { code: 'EPERM', syscall: 'symlink' })
    }
    const link = fs.linkSync
    fs.linkSync = (from, to) => {
      link(from, to)
      if (to === ${JSON.stringify(stateFile)}) fs.writeSync(3, 'Independent edit')
    }
  `)
  const priorState = fs.readFileSync(stateFile)
  const writer = fs.openSync(stateFile, 'a')
  try {
    const closed = JSON.parse(execFileSync(process.execPath, ['--import', lateClose.href, launcher, 'close', dir], {
      stdio: ['ignore', 'pipe', 'pipe', writer], timeout: 20000,
    }))
    assert.equal(closed.ended, true)
    assert.match(closed.warning, /backup cleanup pending/i)
    const displaced = fs.readdirSync(dir).find(name => name.startsWith('state.json.displaced-'))
    const copy = path.join(dir, displaced)
    assert.deepEqual(fs.readFileSync(copy), Buffer.concat([priorState, Buffer.from('Independent edit')]))
    assert.equal(workshop('close').ended, true)
    assert.deepEqual(fs.readFileSync(copy), Buffer.concat([priorState, Buffer.from('Independent edit')]))
    fs.unlinkSync(copy)
  } finally {
    fs.closeSync(writer)
  }
  const fault = pathToFileURL(path.join(temp, 'cleanup.mjs'))
  fs.writeFileSync(fault, `
    import fs from 'node:fs'
    import path from 'node:path'
    const { writeFileSync, unlinkSync, openSync, closeSync } = fs
    let marker
    fs.openSync = (file, flags, ...args) => {
      const fd = openSync(file, flags, ...args)
      if (flags === 'wx' && path.basename(file) === 'preparing') marker = fd
      return fd
    }
    fs.closeSync = fd => {
      closeSync(fd)
      if (fd === marker) {
        marker = undefined
        throw Error('Interrupted preparation')
      }
    }
    fs.writeFileSync = (file, ...args) => {
      writeFileSync(file, ...args)
      if (typeof file === 'string' && path.basename(file) === 'preparing') throw Error('Interrupted preparation')
    }
    fs.unlinkSync = (file, ...args) => {
      if (file === process.env.GUARD) {
        writeFileSync(process.env.GUARD_FAULT, file, { flag: 'wx' })
        throw Error('Guard removal failed')
      }
      if (process.env.BLOCK_LOCK && path.basename(file) === 'session.lock') throw Error('Lock removal failed')
      return unlinkSync(file, ...args)
    }
  `)
  const stalled = { pid: process.pid }
  for (const stallListener of [false, true]) {
    fs.unlinkSync(pause)
    const review = stallListener ? workshop('reopen') : startListener()
    assert.equal(review.url, first.url)
    if (stallListener) fs.writeFileSync(listener, JSON.stringify(stalled))
    const current = stallListener ? stalled : review.listener
    const before = fs.readFileSync(stateFile)
    const command = ['--import', fault.href, launcher]
    try {
      fs.unlinkSync(dir + '/site/index.html')
      await assert.rejects(promisify(execFile)(process.execPath, [...command, 'open', dir], { timeout: 20000 }),
        error => error.code === 1 && /Interrupted preparation/.test(error.stderr))
      const guard = fs.readdirSync(dir).find(name => name.startsWith('resume-'))
      assert.ok(guard)
      assert.equal(fs.existsSync(pause), false)
      assert.deepEqual(workshop('status').listener, current)
      assert.deepEqual(fs.readFileSync(stateFile), before)
      const marker = path.join(dir, guard, 'preparing')
      const injected = path.join(temp, guard + '.fault')
      const closed = JSON.parse(execFileSync(process.execPath, [...command, 'close', dir], {
        env: { ...process.env, GUARD: marker, GUARD_FAULT: injected, BLOCK_LOCK: stallListener ? '1' : '' }, timeout: 20000,
      }))
      assert.equal(fs.readFileSync(injected, 'utf8'), marker)
      assert.ok(fs.existsSync(marker))
      assert.equal(closed.ended, true)
      assert.match(closed.warning, /review closed.*recovery guard cleanup pending.*status DIR.*close DIR/i)
      assert.equal(fs.existsSync(path.join(dir, guard)), true)
      assert.equal(fs.readFileSync(pause, 'utf8'), String(current.pid))
      assert.deepEqual(closed.listener, stallListener ? stalled : null)
      assert.equal(fs.existsSync(dir + '/session.lock'), stallListener)
      if (stallListener) {
        assert.match(closed.warning, /listener cleanup pending.*session lock cleanup pending/i)
        fs.unlinkSync(listener)
      } else assert.doesNotMatch(closed.warning, /listener|session lock/i)
      const committed = fs.readFileSync(stateFile)
      assert.equal(JSON.parse(committed).ended, true)
      assert.equal(JSON.parse(committed).receipt, waiting.receipt)
      await assertStopped()
      const retried = workshop('close')
      assert.equal(retried.ended, true)
      assert.equal(retried.listener, null)
      assert.equal('warning' in retried, false)
      assert.equal(fs.existsSync(path.join(dir, guard)), false)
      assert.equal(fs.existsSync(dir + '/session.lock'), false)
      assert.deepEqual(fs.readFileSync(stateFile), committed)
      assert.equal(fs.readFileSync(pause, 'utf8'), String(current.pid))
    } finally {
      if (stallListener) fs.rmSync(listener, { force: true })
      else if (fs.existsSync(listener)) workshop('pause')
    }
  }
  fs.unlinkSync(pause)
  assert.equal(workshop('reopen').url, first.url)
  fs.writeFileSync(listener, JSON.stringify(stalled))
  try {
    const closed = workshop('close')
    assert.equal(closed.ended, true)
    assert.deepEqual(closed.listener, stalled)
    assert.match(closed.warning, /review closed.*listener cleanup pending.*status DIR/i)
    assert.doesNotMatch(JSON.stringify(closed), /Unconfirmed fixture reply/)
    assert.equal(fs.readFileSync(pause, 'utf8'), String(stalled.pid))
    const committed = fs.readFileSync(stateFile)
    assert.equal(JSON.parse(committed).ended, true)
    assert.equal(JSON.parse(committed).receipt, waiting.receipt)
    await assertStopped()
    assert.deepEqual(workshop('close'), closed)
    assert.deepEqual(fs.readFileSync(stateFile), committed)
    assert.equal(fs.readFileSync(pause, 'utf8'), String(stalled.pid))
  } finally {
    fs.rmSync(listener, { force: true })
  }
  const cleaned = workshop('close')
  assert.equal(cleaned.ended, true)
  assert.equal(cleaned.listener, null)
  assert.equal('warning' in cleaned, false)
  const settled = JSON.parse(fs.readFileSync(stateFile))
  const question = 'Which delivery should be retried?'
  install({ ...settled, receipt: 'Next decision · ' + question,
    followUp: { kind: 'ask', question: 'Q9', questions: ['Q9'], summary: 'Q9 · ' + question } })
  for (const command of ['status', 'reopen', 'open', 'close']) {
    const result = workshop(command)
    assert.match(result.replyPending, /unconfirmed/i)
    assert.equal(result.followUp.question, 'Q9')
    assert.equal(JSON.stringify(result).includes(question), false)
    assert.equal(JSON.parse(fs.readFileSync(stateFile)).receipt, 'Next decision · ' + question)
  }
  install({ ...settled, sequence: JSON.parse(fs.readFileSync(stateFile)).sequence })
  const { prepareSave } = await import(pathToFileURL(path.join(cache, 'session.mjs')))
  for (const replacement of ['Original batch', 'Competing batch']) {
    const target = path.join(temp, 'exclusive.json')
    const prepared = prepareSave(target, 'Original batch')
    prepared.commit(true)
    fs.unlinkSync(target)
    fs.writeFileSync(target, replacement, { flag: 'wx' })
    assert.throws(() => prepared.discard(), /review changed/i)
    assert.equal(fs.readFileSync(target, 'utf8'), replacement)
    assert.equal(fs.readFileSync(target + '.new', 'utf8'), 'Original batch')
    fs.unlinkSync(target)
    fs.unlinkSync(target + '.new')
  }
  for (const replacement of ['Original batch', 'Independent replacement']) {
    const target = path.join(temp, 'release.json')
    const prepared = prepareSave(target, 'Original batch')
    prepared.commit(true)
    const { readFileSync } = fs
    let owner
    fs.readFileSync = (file, ...args) => {
      const bytes = readFileSync(file, ...args)
      if (file === target) {
        fs.readFileSync = readFileSync
        fs.unlinkSync(target + '.new')
        fs.writeFileSync(target + '.new', replacement, { flag: 'wx' })
        owner = fs.statSync(target + '.new').ino
      }
      return bytes
    }
    try {
      assert.throws(() => prepared.discard(), /review changed/i)
    } finally {
      fs.readFileSync = readFileSync
    }
    assert.equal(fs.statSync(target + '.new').ino, owner)
    assert.equal(fs.readFileSync(target + '.new', 'utf8'), replacement)
    assert.equal(fs.readFileSync(target, 'utf8'), 'Original batch')
    fs.unlinkSync(target + '.new')
    fs.unlinkSync(target)
  }
  const cleanup = pathToFileURL(path.join(temp, 'committed.mjs'))
  fs.writeFileSync(cleanup, `
    import fs from 'node:fs'
    import http from 'node:http'
    import path from 'node:path'
    import { Readable } from 'node:stream'
    import { syncBuiltinESMExports } from 'node:module'
    const { BATCH, FAULT } = process.env
    if (FAULT === 'partial') {
      const { openSync, writeSync } = fs
      let output, written
      fs.openSync = (file, flags, ...args) => {
        const fd = openSync(file, flags, ...args)
        if (flags === 'wx' && file.startsWith(BATCH + '.new-')) output = fd
        return fd
      }
      fs.writeSync = (fd, bytes, ...args) => {
        if (fd !== output) return writeSync(fd, bytes, ...args)
        if (!written) return written = writeSync(fd, bytes.subarray(0, 4))
        output = undefined
        throw Object.assign(Error('Disk full'), { code: 'ENOSPC' })
      }
    }
    const conflict = JSON.stringify([{ uid: 'other', tag: 'message', prompt: 'Competing question' }])
    function interrupt() {
      fs.writeFileSync(BATCH, conflict)
      if (FAULT.endsWith('exit')) process.exit(76)
      throw Object.assign(Error('Disk full'), { code: 'ENOSPC' })
    }
    const rename = fs.renameSync
    fs.renameSync = (from, to) => {
      rename(from, to)
      if (from === BATCH + '.new' && FAULT?.startsWith('guard-')) interrupt()
    }
    const link = fs.linkSync
    fs.linkSync = (from, to) => {
      if (to === process.env.BATCH) {
        if (process.env.FAULT === 'space') throw Object.assign(Error('Disk full'), { code: 'ENOSPC' })
        link(from, to)
        if (FAULT.startsWith('install-')) interrupt()
        if (FAULT.startsWith('guard-')) return
        if (process.env.FAULT === 'edit') return fs.writeFileSync(to, 'Independent file')
        if (process.env.FAULT === 'release') {
          const read = fs.readFileSync
          fs.readFileSync = (file, ...args) => {
            const bytes = read(file, ...args)
            if (file === to) {
              fs.readFileSync = read
              fs.writeFileSync(to, 'Independent file')
            }
            return bytes
          }
          return
        }
        fs.unlinkSync(to)
        fs.writeFileSync(to, 'Independent file', { flag: 'wx' })
        return
      }
      if (process.env.EDIT_PROPOSED && path.basename(to) === 'current') {
        link(from, to)
        fs.writeFileSync(from, 'Independent edit')
        return
      }
      if (!process.env.FAIL_CLEANUP && path.basename(to) === 'current') throw Error('EISDIR: cannot link staged state')
      return link(from, to)
    }
    const remove = fs.rmSync
    fs.rmSync = (file, ...args) => {
      if (process.env.FAIL_CLEANUP && ((args[0]?.recursive && fs.existsSync(path.join(file, 'current'))) ||
          (path.basename(file) === 'current' && path.basename(path.dirname(file)).startsWith('.cleanup-'))))
        throw Error('Cleanup unavailable')
      return remove(file, ...args)
    }
    const request = http.request
    http.request = (url, ...args) => {
      if (!url.includes('/api/poll?')) return request(url, ...args)
      fs.appendFileSync(process.env.POLLS, 'P')
      if (process.env.OBSTRUCT) fs.writeFileSync(process.env.OBSTRUCT, 'Independent file', { flag: 'wx' })
      const prompts = process.env.POLL === 'pending' ? [{ uid: 'first', tag: 'message', prompt: 'Pending question' }] : []
      if (process.env.OBSTRUCT?.endsWith('.json')) prompts.push({ uid: 'second', tag: 'message', prompt: 'Another question' })
      const data = JSON.stringify({ status: prompts.length ? 'feedback' : 'ended', prompts })
      const response = Object.assign(Readable.from([Buffer.from(data)]), { statusCode: 200 })
      response.end = () => args.at(-1)(response)
      return response
    }
    syncBuiltinESMExports()
  `)
  for (const outcome of ['confirmation', 'pending', 'ended']) {
    workshop('reopen')
    if (outcome === 'confirmation') install({ ...JSON.parse(fs.readFileSync(stateFile)), receipt: 'Confirmed reply' })
    const before = fs.readFileSync(stateFile)
    const polls = path.join(temp, 'polls')
    fs.writeFileSync(polls, '')
    const poll = (fail, obstruct = '') => JSON.parse(execFileSync(process.execPath, ['--import', cleanup.href, launcher, 'next', dir, '1'], {
      env: { ...process.env, POLL: outcome, POLLS: polls, OBSTRUCT: obstruct, FAIL_CLEANUP: fail ? '1' : '' }, stdio: 'pipe', timeout: 15000,
    }))
    if (outcome === 'pending') {
      const batch = path.join(dir, 'feedback-' + (JSON.parse(before).rounds.length + 1) + '.json')
      fs.writeFileSync(batch + '.new', 'Independent file')
      assert.throws(() => poll(false), /could not save polled feedback.*check the conversation.*resend missing feedback/i)
      assert.equal(fs.existsSync(batch), false)
      assert.equal(fs.readFileSync(batch + '.new', 'utf8'), 'Independent file')
      assert.deepEqual(fs.readFileSync(stateFile), before)
      assert.equal(fs.readFileSync(polls, 'utf8'), '')
      fs.unlinkSync(batch + '.new')
      assert.throws(() => poll(false, batch + '.new'), /could not save polled feedback.*check the conversation.*resend missing feedback/i)
      assert.equal(fs.readFileSync(polls, 'utf8'), 'P')
      assert.equal(fs.existsSync(batch), false)
      assert.equal(fs.readFileSync(batch + '.new', 'utf8'), 'Independent file')
      assert.deepEqual(fs.readFileSync(stateFile), before)
      fs.unlinkSync(batch + '.new')
      assert.throws(() => poll(false, batch), error => {
        assert.match(error.message, /polled feedback retained in feedback-\d+\.json\.new.*check the conversation/i)
        assert.doesNotMatch(error.message, /Pending question|Another question/)
        return true
      })
      assert.throws(() => poll(false), /could not save polled feedback/i)
      assert.equal(fs.readFileSync(polls, 'utf8'), 'PP')
      assert.equal(fs.readFileSync(batch, 'utf8'), 'Independent file')
      assert.deepEqual(JSON.parse(fs.readFileSync(batch + '.new')), [
        { uid: 'first', tag: 'message', prompt: 'Pending question' },
        { uid: 'second', tag: 'message', prompt: 'Another question' },
      ])
      assert.deepEqual(fs.readFileSync(stateFile), before)
      fs.unlinkSync(batch)
      fs.unlinkSync(batch + '.new')
      const { key, brief, notes } = JSON.parse(before)
      const proposal = path.join(temp, 'proposal-held.json')
      fs.writeFileSync(proposal, JSON.stringify({ key, changes: [['/title', 'Revised title']], reply: 'Updated.' }))
      const edits = path.join(temp, 'edit-polls')
      const failedWrite = path.join(temp, 'partial-poll')
      assert.throws(() => execFileSync(process.execPath, ['--import', cleanup.href, launcher, 'next', dir, '1'], {
        env: { ...process.env, POLL: outcome, POLLS: failedWrite, BATCH: batch, FAULT: 'partial' }, stdio: 'pipe', timeout: 15000,
      }), /polled feedback retained in feedback-\d+\.json\.new.*Disk full/i)
      assert.throws(() => poll(false), /could not save polled feedback/i)
      assert.equal(fs.readFileSync(failedWrite, 'utf8'), 'P')
      assert.equal(fs.existsSync(batch), false)
      assert.deepEqual(fs.readdirSync(dir).filter(name => name.startsWith(path.basename(batch) + '.new-')), [])
      assert.deepEqual(JSON.parse(fs.readFileSync(batch + '.new')), [{ uid: 'first', tag: 'message', prompt: 'Pending question' }])
      fs.renameSync(batch + '.new', batch + '.held-partial')
      for (const FAULT of ['install-error', 'install-exit', 'guard-error', 'guard-exit']) {
        const attempts = path.join(temp, FAULT)
        assert.throws(() => execFileSync(process.execPath, ['--import', cleanup.href, launcher, 'next', dir, '1'], {
          env: { ...process.env, POLL: outcome, POLLS: attempts, BATCH: batch, FAULT }, stdio: 'pipe', timeout: 15000,
        }), error => {
          if (FAULT.endsWith('exit')) assert.equal(error.status, 76)
          else assert.match(error.message, /polled feedback retained in feedback-\d+\.json\.new/i)
          assert.doesNotMatch(error.message, /Pending question|Competing question/)
          return true
        })
        const guard = FAULT.startsWith('guard-')
          ? path.join(dir, fs.readdirSync(dir).find(name => name.startsWith(path.basename(batch) + '.new.')))
          : batch + '.new'
        assert.throws(() => poll(false), /could not save polled feedback/i)
        assert.throws(() => workshop('revise', proposal), /pending feedback/i)
        assert.throws(() => workshop('close'), /pending feedback/i)
        assert.equal(fs.readFileSync(attempts, 'utf8'), 'P')
        assert.equal(fs.readFileSync(polls, 'utf8'), 'PP')
        assert.deepEqual(fs.readFileSync(stateFile), before)
        assert.deepEqual(JSON.parse(fs.readFileSync(guard)), [{ uid: 'first', tag: 'message', prompt: 'Pending question' }])
        assert.deepEqual(JSON.parse(fs.readFileSync(batch)), [{ uid: 'other', tag: 'message', prompt: 'Competing question' }])
        fs.renameSync(batch, batch + '.competing-' + FAULT)
        fs.renameSync(guard, batch + '.held-' + FAULT)
      }
      for (const FAULT of ['edit', 'release', 'replace', 'space']) {
        const inPlace = FAULT === 'edit' || FAULT === 'release'
        assert.throws(() => execFileSync(process.execPath, ['--import', cleanup.href, launcher, 'next', dir, '1'], {
          env: { ...process.env, POLL: outcome, POLLS: inPlace ? edits : polls, BATCH: batch, FAULT }, stdio: 'pipe', timeout: 15000,
        }), error => {
          assert.match(error.message, /polled feedback retained in feedback-\d+\.json\.new/i)
          assert.doesNotMatch(error.message, /Pending question/)
          return true
        })
        if (FAULT === 'replace' || inPlace) {
          assert.equal(fs.readFileSync(batch, 'utf8'), 'Independent file')
          assert.notEqual(fs.statSync(batch).ino, fs.statSync(batch + '.new').ino)
          fs.renameSync(batch, batch + '.competing-' + FAULT)
        }
        assert.equal(fs.existsSync(batch), false)
        assert.throws(() => workshop('revise', proposal), /pending feedback.*json.new/i)
        const edit = await fetch(endpoint + '/brief', {
          method: 'POST', headers: { origin, 'content-type': 'application/json' },
          body: JSON.stringify({ action: 'save', key, brief: brief + ' Edited.', notes }),
          signal: AbortSignal.timeout(3000),
        })
        assert.equal(edit.status, 409)
        assert.match((await edit.json()).error, /pending feedback.*json.new/i)
        assert.throws(() => workshop('close'), /pending feedback.*json.new/i)
        assert.equal((await fetch(first.url, { signal: AbortSignal.timeout(3000) })).status, 200)
        assert.deepEqual(fs.readFileSync(stateFile), before)
        assert.deepEqual(JSON.parse(fs.readFileSync(batch + '.new')), [{ uid: 'first', tag: 'message', prompt: 'Pending question' }])
        if (FAULT === 'replace' || inPlace) fs.renameSync(batch + '.new', batch + '.held-' + FAULT)
        else fs.renameSync(batch + '.new', batch)
      }
      assert.equal(fs.readFileSync(edits, 'utf8'), 'PP')
    }
    assert.throws(() => poll(false), outcome === 'confirmation' ? /pause DIR.*receipt stays pending/i : /EISDIR/)
    assert.deepEqual(fs.readFileSync(stateFile), before)
    if (outcome === 'ended') {
      assert.throws(() => execFileSync(process.execPath, ['--import', cleanup.href, launcher, 'next', dir, '1'], {
        env: { ...process.env, POLL: outcome, POLLS: polls, EDIT_PROPOSED: '1' }, stdio: 'pipe', timeout: 15000,
      }), /review changed.*retry/i)
      const folder = path.join(dir, fs.readdirSync(dir).find(name => name.startsWith('resume-')))
      assert.deepEqual(fs.readFileSync(stateFile), before)
      assert.deepEqual(fs.readFileSync(folder + '/original/state.json'), before)
      assert.equal(fs.readFileSync(folder + '/new/state.json', 'utf8'), 'Independent edit')
      const expected = fs.readFileSync(folder + '/expected/state.json')
      assert.equal(JSON.parse(expected).ended, true)
      fs.writeFileSync(folder + '/new/state.json', expected)
      workshop('open')
    }
    if (outcome === 'pending') {
      const batch = path.join(dir, 'feedback-' + (JSON.parse(before).rounds.length + 1) + '.json')
      const saved = fs.readFileSync(batch)
      assert.throws(() => workshop('close'), /pending feedback/i)
      assert.deepEqual(fs.readFileSync(batch), saved)
      assert.deepEqual(fs.readFileSync(stateFile), before)
    }
    const result = poll(true)
    const status = workshop('status')
    assert.match(result.warning, /saved.*cleanup pending.*open DIR.*Cleanup unavailable/i)
    assert.doesNotMatch(result.warning, /pause DIR|receipt stays pending/i)
    assert.doesNotMatch(result.warning, /resend missing feedback/i)
    assert.equal(result.replyPending, undefined)
    assert.equal(status.replyPending, undefined)
    assert.equal(result.ended, outcome === 'ended')
    assert.equal(status.ended, result.ended)
    assert.deepEqual(result.pending, status.pending)
    if (outcome === 'pending') {
      assert.equal(fs.readFileSync(polls, 'utf8'), 'PPPP')
      assert.equal(result.pending[0].prompt, 'Pending question')
      const answer = path.join(temp, 'answer.json')
      fs.writeFileSync(answer, JSON.stringify({ key: result.key, changes: [], reply: 'Answered.' }))
      workshop('open')
      workshop('reply', answer)
    }
  }
  workshop('reopen')
  const exchangeRace = pathToFileURL(path.join(temp, 'exchange-race.mjs'))
  fs.writeFileSync(exchangeRace, `
    import fs from 'node:fs'
    const { linkSync, renameSync, unlinkSync, openSync, writeSync } = fs
    const target = process.env.TARGET
    if (process.env.EDIT) {
      const fd = openSync(target, 'r+')
      const read = fs.readFileSync
      fs.readFileSync = (file, ...args) => {
        const bytes = read(file, ...args)
        if (typeof file === 'string' && file.startsWith(target + '.') && fs.statSync(file).ino === fs.fstatSync(fd).ino) {
          fs.readFileSync = read
          fs.ftruncateSync(fd)
          writeSync(fd, 'Independent edit')
          fs.closeSync(fd)
        }
        return bytes
      }
    }
    let request
    fs.openSync = (file, flags, ...args) => {
      const fd = openSync(file, flags, ...args)
      if (file === target && (flags & fs.constants.O_RDWR)) request = fd
      return fd
    }
    fs.writeSync = (fd, ...args) => {
      if (fd === request) replace(target)
      return writeSync(fd, ...args)
    }
    function replace(file) {
      if (!process.env.CLAIM && file === target && fs.existsSync(target + '.incoming')) renameSync(target + '.incoming', target)
    }
    fs.linkSync = (from, to) => { replace(to); return linkSync(from, to) }
    fs.renameSync = (from, to) => {
      replace(from)
      replace(to)
      renameSync(from, to)
      if (from === process.env.CLAIM) renameSync(target + '.incoming', target)
    }
    fs.unlinkSync = file => { replace(file); return unlinkSync(file) }
  `)
  const packet = dir + '/request.json'
  const design = dir + '/pending.json'
  function race(target, command, arg) {
    const other = JSON.stringify({ key: 'independent', feedback: [], design: {} })
    fs.writeFileSync(target + '.incoming', other)
    assert.throws(() => execFileSync(process.execPath, ['--import', exchangeRace.href, launcher, command, dir, arg],
      { env: { ...process.env, TARGET: target }, stdio: 'pipe', timeout: 15000 }), /exchange conflict/i)
    assert.equal(fs.readFileSync(target, 'utf8'), other)
    fs.unlinkSync(target)
  }
  const preparedWrite = pathToFileURL(path.join(temp, 'prepared-write.mjs'))
  fs.writeFileSync(preparedWrite, `
    import fs from 'node:fs'
    const { openSync, writeFileSync, writeSync } = fs
    const { TARGET, MODE } = process.env
    let output, temporary
    fs.openSync = (file, ...args) => {
      const fd = openSync(file, ...args)
      if (typeof file === 'string' && file.startsWith(TARGET)) {
        output = fd
        temporary = file
      }
      return fd
    }
    let partial = false
    fs.writeSync = (file, text, ...args) => {
      if (file !== output) return writeSync(file, text, ...args)
      if (MODE === 'partial' || MODE === 'partial-edit') {
        if (!partial) {
          partial = true
          return writeSync(file, text.subarray(0, 4))
        }
        output = undefined
        if (MODE === 'partial-edit') writeFileSync(temporary, 'Independent edit')
        throw Error('Incomplete write')
      }
      output = undefined
      const count = writeSync(file, text, ...args)
      writeFileSync(temporary, 'Independent edit')
      return count
    }
  `)
  const beforeEdit = fs.readFileSync(stateFile)
  assert.throws(() => execFileSync(process.execPath, ['--import', preparedWrite.href, launcher, 'close', dir],
    { env: { ...process.env, TARGET: stateFile + '.new-' }, stdio: 'pipe', timeout: 15000 }), /review changed.*state.json.new/i)
  const temporaryState = path.join(dir, fs.readdirSync(dir).find(name => name.startsWith('state.json.new-')))
  assert.equal(fs.readFileSync(temporaryState, 'utf8'), 'Independent edit')
  fs.unlinkSync(temporaryState)
  assert.deepEqual(fs.readFileSync(stateFile), beforeEdit)
  assert.equal(workshop('status').ended, false)
  const number = JSON.parse(fs.readFileSync(stateFile)).rounds.length + 1
  fs.writeFileSync(dir + '/feedback-' + number + '.json', JSON.stringify([{ uid: 'one', tag: 'message', prompt: 'Check delivery' }]))
  function obstruct(target) {
    fs.writeFileSync(target + '.new', 'Independent temporary file')
    assert.throws(() => execFileSync(process.execPath, [launcher, 'exchange', dir, '1'],
      { stdio: 'pipe', timeout: 15000 }), /exchange conflict.*json.new/i)
    assert.equal(fs.readFileSync(target + '.new', 'utf8'), 'Independent temporary file')
    fs.unlinkSync(target + '.new')
  }
  obstruct(design)
  const beforeExchange = fs.readFileSync(stateFile)
  const noChange = path.join(temp, 'no-change.json')
  fs.writeFileSync(noChange, JSON.stringify({ key: JSON.parse(beforeExchange).pending.key, changes: [], reply: 'Received' }))
  for (const defect of ['summary', 'nested', 'missing']) {
    const review = JSON.parse(beforeExchange)
    const model = review.pending.model
    if (defect === 'missing') delete review.pending.model
    else if (defect === 'nested') {
      model.questions.push({ id: 'Q2', prompt: 'Continue?', recommendation: 'Yes', why: 'Confirm the change', when: '' })
    } else delete model.summary
    const malformed = Buffer.from(JSON.stringify(review))
    fs.writeFileSync(stateFile, malformed)
    try {
      if (defect === 'missing') assert.deepEqual(workshop('status').pending, review.pending.feedback)
      for (const cmd of ['next', 'exchange', 'preview', 'reply']) {
        assert.throws(() => workshop(cmd, ['next', 'exchange'].includes(cmd) ? '1' : noChange), /review changed/i)
        assert.equal(fs.existsSync(packet + '.new'), false)
        assert.equal(fs.existsSync(design + '.new'), false)
        assert.deepEqual(fs.readFileSync(stateFile), malformed)
        assert.equal(fs.existsSync(packet), false)
        assert.equal(fs.existsSync(design), false)
      }
    } finally {
      fs.writeFileSync(stateFile, beforeExchange)
    }
  }
  race(design, 'exchange', '1')
  for (const target of [design, packet]) for (const mode of ['partial', 'edited', 'partial-edit']) {
    const temporary = target + '.new'
    assert.throws(() => execFileSync(process.execPath, ['--import', preparedWrite.href, launcher, 'exchange', dir, '1'],
      { env: { ...process.env, TARGET: temporary, MODE: mode }, stdio: 'pipe', timeout: 15000 }),
      mode === 'partial' ? /Incomplete write/ : /review changed.*json.new/i)
    assert.equal(fs.existsSync(target), false)
    if (mode === 'partial') assert.equal(fs.existsSync(temporary), false)
    else {
      assert.equal(fs.readFileSync(temporary, 'utf8'), 'Independent edit')
      fs.unlinkSync(temporary)
    }
  }
  obstruct(packet)
  race(packet, 'exchange', '1')
  const exchange = workshop('exchange', '1')
  const valid = fs.readFileSync(packet)
  const staleExchange = pathToFileURL(path.join(temp, 'stale-exchange.mjs'))
  fs.writeFileSync(staleExchange, `
    import fs from 'node:fs'
    const { readFileSync, existsSync } = fs
    const { RESPONSE, STATE, MODE } = process.env
    const { renameSync } = fs
    if (MODE === 'answer') fs.renameSync = (from, to) => {
      renameSync(from, to)
      if (from === STATE && existsSync(RESPONSE + '.incoming')) renameSync(RESPONSE + '.incoming', RESPONSE)
    }
    function change() {
      fs.renameSync(STATE + '.incoming', STATE)
    }
    fs.readFileSync = (file, ...args) => {
      const bytes = readFileSync(file, ...args)
      if (file === RESPONSE && MODE !== 'answer') change()
      return bytes
    }
    fs.existsSync = file => {
      if (MODE === 'timeout' && file === RESPONSE && existsSync(STATE + '.incoming')) change()
      return existsSync(file)
    }
  `)
  const pendingBytes = fs.readFileSync(stateFile)
  const pendingDesign = fs.readFileSync(design)
  const replyFile = dir + '/exchange-' + exchange.key + '.json'
  for (const extra of [{ independent: true }, { error: {} }, { error: 'x'.repeat(501) }]) {
    const edited = JSON.stringify({ ...JSON.parse(valid), ...extra })
    fs.writeFileSync(packet, edited)
    assert.match(workshop('status').warning, /exchange conflict.*request.json/i)
    assert.throws(() => workshop('exchange', '1'), /exchange conflict.*request.json/i)
    fs.writeFileSync(replyFile, '{')
    assert.throws(() => workshop('exchange', '1'), /exchange conflict.*request.json/i)
    assert.equal(fs.readFileSync(packet, 'utf8'), edited)
    assert.equal(fs.readFileSync(replyFile, 'utf8'), '{')
    assert.deepEqual(fs.readFileSync(stateFile), pendingBytes)
    assert.deepEqual(fs.readFileSync(design), pendingDesign)
    fs.unlinkSync(replyFile)
    fs.writeFileSync(packet, valid)
  }
  for (const field of ['feedback', 'model']) for (const mode of ['apply', 'reject', 'timeout']) {
    const changed = JSON.parse(pendingBytes)
    if (field === 'feedback') changed.pending.feedback[0].prompt = 'Updated feedback'
    else changed.pending.model.title = 'Updated design'
    const edited = JSON.stringify(changed)
    fs.writeFileSync(stateFile + '.incoming', edited)
    const reply = mode === 'reject' ? '{' : JSON.stringify({ key: exchange.key, changes: [], reply: 'Checked.' })
    if (mode !== 'timeout') fs.writeFileSync(replyFile, reply)
    assert.throws(() => execFileSync(process.execPath, ['--import', staleExchange.href, launcher, 'exchange', dir, '1'],
      { env: { ...process.env, RESPONSE: replyFile, STATE: stateFile, MODE: mode }, stdio: 'pipe', timeout: 15000 }),
      /review changed.*state.json.*retry/i)
    assert.equal(fs.readFileSync(stateFile, 'utf8'), edited)
    assert.deepEqual(fs.readFileSync(packet), valid)
    assert.deepEqual(fs.readFileSync(design), pendingDesign)
    if (mode !== 'timeout') {
      assert.equal(fs.readFileSync(replyFile, 'utf8'), reply)
      fs.renameSync(packet, packet + '.saved')
      fs.renameSync(design, design + '.saved')
      assert.throws(() => workshop('exchange', '1'), /exchange conflict.*exchange-.*retry/i)
      assert.equal(fs.readFileSync(replyFile, 'utf8'), reply)
      assert.equal(fs.readFileSync(stateFile, 'utf8'), edited)
      assert.equal(fs.existsSync(packet), false)
      fs.unlinkSync(design)
      fs.renameSync(design + '.saved', design)
      fs.renameSync(packet + '.saved', packet)
      fs.unlinkSync(replyFile)
    }
    fs.writeFileSync(stateFile, pendingBytes)
  }
  const submitted = JSON.stringify({ key: exchange.key, changes: [] })
  fs.writeFileSync(replyFile, submitted)
  obstruct(packet)
  assert.deepEqual(fs.readFileSync(packet), valid)
  assert.equal(fs.readFileSync(replyFile, 'utf8'), submitted)
  assert.equal(JSON.parse(fs.readFileSync(stateFile)).pending.key, exchange.key)
  const retried = workshop('exchange', '1')
  const rejection = JSON.parse(fs.readFileSync(packet))
  assert.equal(rejection.key, exchange.key)
  assert.ok(rejection.error)
  assert.equal(retried.error, rejection.error)
  assert.equal(fs.readFileSync(dir + '/exchange-' + exchange.key + '.rejected.json', 'utf8'), submitted)
  assert.equal(fs.existsSync(replyFile), false)
  fs.writeFileSync(dir + '/exchange-' + exchange.key + '.json', JSON.stringify({ key: exchange.key, changes: [] }))
  race(packet, 'exchange', '1')
  fs.writeFileSync(packet, valid)
  const response = path.join(temp, 'delivery.json')
  fs.writeFileSync(response, JSON.stringify({ key: exchange.key, changes: [], reply: 'Delivery checked.' }))
  race(packet, 'reply', response)
  assert.ok(workshop('status').replyPending)
  workshop('open')
  assert.equal(fs.existsSync(design), false)
  assert.equal(workshop('next', '1').replyPending, undefined)
  {
    const n = JSON.parse(fs.readFileSync(stateFile)).rounds.length + 1
    fs.writeFileSync(dir + '/feedback-' + n + '.json', JSON.stringify([{ uid: 'item', tag: 'message', prompt: 'Check retry' }]))
    const { key } = workshop('exchange', '1')
    const saved = fs.readFileSync(packet)
    const reply = dir + '/exchange-' + key + '.json'
    const bytes = JSON.stringify({ key, changes: [], reply: 'Saved after retry.' })
    fs.writeFileSync(reply, bytes)
    const round = dir + '/r' + n + '.json'
    fs.mkdirSync(round)
    try {
      assert.throws(() => workshop('exchange', '1'), /EISDIR/)
      assert.deepEqual(fs.readFileSync(packet), saved)
      assert.equal(fs.readFileSync(reply, 'utf8'), bytes)
      assert.equal(JSON.parse(fs.readFileSync(stateFile)).pending.key, key)
    } finally {
      fs.rmdirSync(round)
    }
    const batch = dir + '/feedback-' + n + '.json'
    const before = fs.readFileSync(stateFile)
    const replacement = JSON.stringify([{ uid: 'item', tag: 'message', prompt: 'Independent question' }])
    fs.renameSync(batch, batch + '.held')
    fs.writeFileSync(batch, replacement, { flag: 'wx' })
    assert.throws(() => workshop('exchange', '1'), /review changed.*state\.json/i)
    assert.deepEqual(fs.readFileSync(stateFile), before)
    assert.deepEqual(fs.readFileSync(packet), saved)
    assert.equal(fs.readFileSync(reply, 'utf8'), bytes)
    assert.equal(fs.readFileSync(batch, 'utf8'), replacement)
    const staged = fs.readdirSync(dir).find(name => name.startsWith('resume-'))
    assert.deepEqual(fs.readFileSync(path.join(dir, staged, 'original/state.json')), before)
    assert.throws(() => workshop('close'), /pending feedback/i)
    assert.deepEqual(fs.readFileSync(stateFile), before)
    assert.equal(fs.readFileSync(batch, 'utf8'), replacement)
    fs.renameSync(batch, batch + '.independent')
    fs.renameSync(batch + '.held', batch)
    assert.equal(workshop('open').url, first.url)
    const pending = fs.readFileSync(stateFile)
    const snapshot = fs.readFileSync(dir + '/site/snapshot.json')
    fs.writeFileSync(reply, JSON.stringify({ key, changes: [], reply: 'Superseded answer.' }))
    fs.writeFileSync(reply + '.incoming', bytes, { flag: 'wx' })
    assert.throws(() => execFileSync(process.execPath, ['--import', staleExchange.href, launcher, 'exchange', dir, '1'],
      { env: { ...process.env, RESPONSE: reply, STATE: stateFile, MODE: 'answer' }, stdio: 'pipe', timeout: 15000 }),
      /review changed.*state\.json/i)
    assert.deepEqual(fs.readFileSync(stateFile), pending)
    assert.deepEqual(fs.readFileSync(dir + '/site/snapshot.json'), snapshot)
    assert.deepEqual(fs.readFileSync(packet), saved)
    assert.equal(fs.readFileSync(reply, 'utf8'), bytes)
    assert.equal(workshop('open').url, first.url)
    assert.equal(workshop('exchange', '1').reply, 'Saved after retry.')
    assert.equal(JSON.parse(fs.readFileSync(round)).reply, 'Saved after retry.')
  }
  for (const change of ['button', 'message', 'legacy', 'legacy-button', 'legacy-command', 'legacy-layout', 'legacy-focus',
    'legacy-answers', 'legacy-picked', 'legacy-outdated', 'legacy-invalid']) {
    const state = JSON.parse(fs.readFileSync(stateFile))
    const n = state.rounds.length + 1
    const batch = path.join(dir, 'feedback-' + n + '.json')
    const message = 'Pasted text\n\nCanvas focus: {}'
    const focus = JSON.stringify({ revision: state.key })
    const items = [
      { uid: 'action', tag: 'button', prompt: 'Workshop / resume\n\nContext data:\n' + JSON.stringify({ key: state.key, command: 'resume' }) },
      { uid: 'question', tag: 'message', prompt: message + '\n\nCanvas focus: ' + focus },
    ]
    const questionnaire = ['legacy-answers', 'legacy-picked', 'legacy-outdated', 'legacy-invalid'].includes(change)
    const action = { key: state.key, command: 'answers', answers: [0], picked: ['Q1'] }
    const button = () => 'Workshop / answers\n\nContext data:\n' + JSON.stringify(action)
    if (change === 'legacy-outdated') action.key = 'earlier'
    if (change === 'legacy-invalid') action.answers = []
    if (questionnaire) items[0].prompt = button()
    if (change === 'legacy-layout') items[0] = { uid: 'action', tag: 'layout-warnings', prompt: 'Layout' }
    if (change === 'legacy-focus') items[0] = { uid: 'action', tag: 'message', prompt: 'Question\n\nCanvas focus: {' }
    const original = JSON.stringify(items)
    fs.writeFileSync(batch, original, { flag: 'wx' })
    const { key, pending } = workshop('next', '1')
    assert.equal(pending.length, 1)
    assert.equal(pending[0].prompt, message)
    assert.equal(pending[0].focus, focus)
    const saved = JSON.parse(fs.readFileSync(stateFile))
    assert.equal(saved.pending.outcomes[0].uid, 'action')
    const checksum = saved.pending.batchChecksum
    assert.match(checksum, /^[a-f0-9]{64}$/)
    if (change.startsWith('legacy')) {
      delete saved.pending.batchChecksum
      saved.pending.feedback[0].prompt = 'Pasted text'
      saved.pending.feedback[0].focus = '{}'
      fs.writeFileSync(stateFile, JSON.stringify(saved))
    }
    const before = fs.readFileSync(stateFile)
    if (questionnaire) {
      const deferred = ['legacy-outdated', 'legacy-invalid'].includes(change)
      assert.equal(saved.pending.outcomes[0].verdict, deferred ? 'Deferred' : 'Proposed')
      if (change === 'legacy-answers') action.answers = [1]
      if (change === 'legacy-picked') action.picked = []
      if (change === 'legacy-outdated') action.key = state.key
      if (change === 'legacy-invalid') action.answers = [0]
      items[0].prompt = button()
    } else if (change === 'legacy-command') items[0].prompt = items[0].prompt.replaceAll('resume', 'poll')
    else if (change === 'button' || change.startsWith('legacy-')) items[0] = { uid: 'action', tag: 'message', prompt: 'Independent question' }
    else items[1].prompt = items[1].prompt.replace('Pasted text', 'Changed text')
    const replacement = JSON.stringify(items)
    fs.writeFileSync(batch, replacement)
    fs.writeFileSync(response, JSON.stringify({ key, changes: [], reply: 'Mixed feedback reviewed.' }))
    const viaExchange = ['legacy-button', 'legacy-picked', 'legacy-invalid'].includes(change)
    if (viaExchange) {
      assert.equal(workshop('exchange', '1').key, key)
      fs.copyFileSync(response, dir + '/exchange-' + key + '.json', fs.constants.COPYFILE_EXCL)
    }
    const submit = () => viaExchange ? workshop('exchange', '1') : workshop('reply', response)
    assert.throws(submit, /review changed.*state\.json/i)
    assert.deepEqual(fs.readFileSync(stateFile), before)
    assert.equal(fs.readFileSync(batch, 'utf8'), replacement)
    fs.renameSync(batch, batch + '.independent')
    fs.writeFileSync(batch, original, { flag: 'wx' })
    assert.equal(workshop('open').url, first.url)
    assert.equal(submit().reply, 'Mixed feedback reviewed.')
    const resolved = fs.readFileSync(stateFile, 'utf8')
    assert.equal(JSON.parse(resolved).pending, undefined)
    assert.equal(JSON.parse(resolved).rounds.length, n)
    assert.ok(!resolved.includes(checksum))
    assert.ok(!fs.readFileSync(path.join(dir, 'r' + n + '.json'), 'utf8').includes(checksum))
  }
  {
    const n = JSON.parse(fs.readFileSync(stateFile)).rounds.length + 1
    fs.writeFileSync(dir + '/feedback-' + n + '.json', JSON.stringify([{ uid: 'item', tag: 'message', prompt: 'Check ownership' }]))
    const { key } = workshop('exchange', '1')
    const edited = JSON.stringify({ ...JSON.parse(fs.readFileSync(packet)), independent: true })
    fs.writeFileSync(packet, edited)
    const bytes = fs.readFileSync(design)
    fs.writeFileSync(response, JSON.stringify({ key, changes: [], reply: 'Checked ownership.' }))
    assert.equal(workshop('reply', response).reply, 'Checked ownership.')
    assert.equal(fs.readFileSync(packet, 'utf8'), edited)
    assert.deepEqual(fs.readFileSync(design), bytes)
    fs.unlinkSync(packet)
    fs.unlinkSync(design)
  }
  for (const name of ['request.json', 'pending.json', 'reply']) {
    const n = JSON.parse(fs.readFileSync(stateFile)).rounds.length + 1
    fs.writeFileSync(dir + '/feedback-' + n + '.json', JSON.stringify([{ uid: 'item', tag: 'message', prompt: 'Check cleanup' }]))
    const { key } = workshop('exchange', '1')
    const rejected = name === 'reply'
    const target = dir + '/' + (rejected ? 'exchange-' + key + '.json' : name)
    fs.writeFileSync(response, JSON.stringify({ key, changes: [], reply: 'Cleanup checked.' }))
    if (rejected) fs.writeFileSync(target, JSON.stringify({ key, changes: [] }))
    const args = rejected ? ['exchange', dir, '1'] : ['reply', dir, response]
    assert.throws(() => execFileSync(process.execPath, ['--import', exchangeRace.href, launcher, ...args],
      { env: { ...process.env, TARGET: target, EDIT: '1' }, stdio: 'pipe', timeout: 15000 }), /exchange conflict/i)
    assert.equal(fs.readFileSync(target, 'utf8'), 'Independent edit')
    fs.unlinkSync(target)
    if (rejected) workshop('reply', response)
    else workshop('open')
    assert.equal(workshop('next', '1').replyPending, undefined)
  }
  for (const target of [packet, design]) {
    const n = JSON.parse(fs.readFileSync(stateFile)).rounds.length + 1
    fs.writeFileSync(dir + '/feedback-' + n + '.json', JSON.stringify([{ uid: 'item', tag: 'message', prompt: 'Check access' }]))
    const current = workshop('exchange', '1')
    const sibling = target === packet ? design : packet
    const bytes = fs.readFileSync(sibling)
    fs.unlinkSync(target)
    fs.mkdirSync(target)
    fs.writeFileSync(target + '/other', 'Independent entry')
    fs.writeFileSync(response, JSON.stringify({ key: current.key, changes: [], reply: 'Checked access.' }))
    workshop('reply', response)
    assert.equal(workshop('status').pending, undefined)
    assert.equal(fs.readFileSync(target + '/other', 'utf8'), 'Independent entry')
    assert.deepEqual(fs.readFileSync(sibling), bytes)
    fs.rmSync(target, { recursive: true })
    fs.unlinkSync(sibling)
  }
  for (const recovery of [false, true]) for (const requested of [false, true]) {
    const n = JSON.parse(fs.readFileSync(stateFile)).rounds.length + 1
    fs.writeFileSync(dir + '/feedback-' + n + '.json', JSON.stringify([{ uid: 'item', tag: 'message', prompt: 'Original feedback' }]))
    const current = workshop('exchange', '1')
    const replacement = JSON.parse(fs.readFileSync(packet))
    replacement.feedback[0].prompt = 'Independent feedback'
    const bytes = fs.readFileSync(design)
    if (!requested) fs.unlinkSync(packet)
    fs.writeFileSync(packet + '.incoming', JSON.stringify(replacement))
    fs.writeFileSync(response, JSON.stringify({ key: current.key, changes: [], reply: 'Checked.' }))
    if (recovery) {
      const blocked = dir + '/site/snapshot.json.blocked'
      fs.mkdirSync(blocked)
      try {
        const fault = new URL('./publication-fault.mjs', import.meta.url)
        assert.throws(() => execFileSync(process.execPath, ['--import', fault.href, launcher, 'reply', dir, response],
          { stdio: 'pipe', timeout: 15000 }), /review was saved/i)
      } finally {
        fs.rmdirSync(blocked)
      }
    }
    const args = recovery ? ['open', dir] : ['reply', dir, response]
    assert.throws(() => execFileSync(process.execPath, ['--import', exchangeRace.href, launcher, ...args],
      { env: { ...process.env, TARGET: packet, CLAIM: design }, stdio: 'pipe', timeout: 15000 }), /exchange conflict/i)
    workshop('open')
    assert.equal(fs.readFileSync(packet, 'utf8'), JSON.stringify(replacement))
    assert.deepEqual(fs.readFileSync(design), bytes)
    fs.unlinkSync(packet)
    fs.unlinkSync(design)
    assert.equal(workshop('next', '1').replyPending, undefined)
  }
  startListener()
  assert.equal(workshop('pause').listener, null)
  await recoverMissingPage(false)
  const interrupted = pathToFileURL(path.join(temp, 'interrupt-close.mjs'))
  fs.writeFileSync(interrupted, `
    import children from 'node:child_process'
    import { syncBuiltinESMExports } from 'node:module'
    const execute = children.execFileSync
    children.execFileSync = (file, args, options) => {
      if (args[1] !== 'stop') return execute(file, args, options)
      if (process.env.STEP === 'stopped') execute(file, args, options)
      process.exit(17)
    }
    syncBuiltinESMExports()
  `)
  for (const STEP of ['prepared', 'stopped']) {
    const before = fs.readFileSync(stateFile)
    await assert.rejects(promisify(execFile)(process.execPath, ['--import', interrupted.href, launcher, 'close', dir],
      { env: { ...process.env, STEP }, timeout: 15000 }), error => error.code === 17)
    assert.deepEqual(fs.readFileSync(stateFile), before)
    assert.equal(fs.existsSync(stateFile + '.new'), false)
    assert.equal(workshop('open').url, first.url)
    assert.equal(workshop('close').ended, true)
    assert.equal(workshop('close').ended, true)
    assert.equal(workshop('reopen').url, first.url)
  }
  for (const command of ['next', 'open', 'revise']) {
    const prior = JSON.parse(fs.readFileSync(stateFile))
    const edit = temp + '/detached.json'
    if (command === 'next') install({ ...prior, receipt: 'Private confirmation' })
    if (command === 'revise')
      fs.writeFileSync(edit, JSON.stringify({ key: prior.key, changes: [['/title', 'Independent proposal']], reply: 'Updated.' }))
    const before = fs.readFileSync(stateFile)
    const writer = fs.openSync(stateFile, 'a')
    try {
      const args = command === 'next' ? ['1'] : command === 'revise' ? [edit] : []
      const run = () => execFileSync(process.execPath, ['--import', lateClose.href, launcher, command, dir, ...args], {
        env: { ...process.env, PORTABLE: command === 'open' ? '1' : '' },
        stdio: ['ignore', 'pipe', 'pipe', writer], timeout: 20000,
      })
      if (command === 'next') {
        const result = JSON.parse(run())
        assert.match(result.warning, /reply confirmation saved.*cleanup pending/i)
        assert.doesNotMatch(JSON.stringify(result), /private confirmation|receipt stays pending/i)
        assert.equal(workshop('status').replyPending, undefined)
      } else assert.throws(run, /review was saved.*finish publishing/i)
      const staged = path.join(dir, fs.readdirSync(dir).find(name => name.startsWith('resume-')))
      const actual = fs.readFileSync(stateFile)
      assert.deepEqual(fs.readFileSync(staged + '/expected/state.json'), actual)
      assert.deepEqual(fs.readFileSync(staged + '/original/state.json'), before)
      const detached = staged + '/old/state.json'
      assert.deepEqual(fs.readFileSync(detached), Buffer.concat([before, Buffer.from('Independent edit')]))
      assert.throws(() => workshop('open'), /review changed/i)
      assert.deepEqual(fs.readFileSync(stateFile), actual)
      fs.truncateSync(detached, before.length)
      assert.equal(workshop('open').url, first.url)
    } finally {
      fs.closeSync(writer)
    }
  }
  const beforeClose = fs.readFileSync(stateFile)
  fs.mkdirSync(stateFile + '.blocked')
  try {
    const block = new URL('./publication-fault.mjs', import.meta.url)
    assert.throws(() => execFileSync(process.execPath, ['--import', block.href, launcher, 'close', dir],
      { stdio: 'pipe', timeout: 15000 }), /cannot rename.*state.json/i)
    assert.deepEqual(fs.readFileSync(stateFile), beforeClose)
    const page = await fetch(first.url, { signal: AbortSignal.timeout(3000) })
    assert.equal(page.status, 200)
    assert.equal(page.url, first.url)
    assert.equal((await (await fetch(origin + '/health')).json()).state_id, JSON.parse(health).state_id)
  } finally {
    fs.rmdirSync(stateFile + '.blocked')
  }
  assert.equal(workshop('close').ended, true)
  workshop('reopen')
  assert.equal(workshop('close').ended, true)
  console.log('Workshop kept the review after disconnect and closed it after recovery.')
})
