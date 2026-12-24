import assert from 'node:assert/strict'
import { execFile, execFileSync } from 'node:child_process'
import fs from 'node:fs'
import { createServer } from 'node:http'
import os from 'node:os'
import path from 'node:path'
import { chromium } from 'playwright'
import { promisify } from 'node:util'
import { setTimeout as delay } from 'node:timers/promises'

const scripts = path.resolve(import.meta.dirname, '../../skills/workshop/scripts')
const launcher = scripts + '/workshop.mjs'
const { cache } = JSON.parse(execFileSync(process.execPath, [launcher, 'readiness']))
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-disconnect-'))
const dir = temp + '/review'
const workshop = (cmd, ...args) => JSON.parse(execFileSync(process.execPath, [launcher, cmd, dir, ...args]))
const first = workshop('open', scripts + '/workshop/example.json')
const { origin, port } = new URL(first.url)
try {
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
  execFileSync(process.execPath, [cache + '/editor/dist/cli.mjs', 'stop', '--port', port], {
    env: { ...process.env, LAVISH_AXI_STATE_DIR: dir + '/runtime', LAVISH_AXI_HOST: '127.0.0.1' },
  })

  // On 0de983c2 a disconnected editor could leave a saved review marked ended.
  const saved = fs.readFileSync(dir + '/state.json')
  const requests = []
  const listener = dir + '/listener.json'
  async function refused(command, expected = [], guidance = /retry/i) {
    const before = fs.readFileSync(dir + '/state.json')
    const args = ['next', 'exchange'].includes(command) ? ['1'] : []
    await assert.rejects(promisify(execFile)(process.execPath, [launcher, command, dir, ...args], { timeout: 15000 }),
      error => error.code === 1 && error.stderr.includes(port) && /retry/i.test(error.stderr) && guidance.test(error.stderr))
    assert.deepEqual(requests.splice(0), expected)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), before)
  }
  const pending = Buffer.from(JSON.stringify({ ...JSON.parse(saved), receipt: 'Review updated.' }))
  const verified = new WeakSet()
  let partial = false
  let stall = false
  let identity = health
  let status = 200
  let disappear = false
  let acknowledge = false
  let dropProbe = false
  const server = createServer((req, res) => {
    const route = req.url.split('?')[0]
    if (route !== '/health' || req.method !== 'GET') {
      requests.push([req.method, route, verified.has(req.socket)])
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
    if (dropProbe) {
      dropProbe = false
      return req.socket.destroy()
    }
    if (disappear) server.close()
    verified.add(req.socket)
    res.writeHead(status, { 'Content-Type': 'application/json', Connection: partial ? 'keep-alive' : 'close' })
    if (stall && !partial) return res.write('{"app":')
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
    acknowledge = true
    await refused('close', [['POST', '/shutdown', true]], /shutdown/i)
    assert.equal(dropProbe, false)
    assert.equal(server.listening, true)
    acknowledge = false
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
    const reply = '/api/' + new URL(first.url).pathname.split('/').at(-1) + '/agent-reply'
    await refused('next', [['POST', reply, true]], /check the conversation/i)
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
  for (const withListener of [false, true]) {
    await listen()
    if (withListener) fs.writeFileSync(listener, JSON.stringify({ pid: process.pid }))
    const pause = dir + '/pause'
    const timer = setInterval(() => {
      if (fs.existsSync(pause)) fs.rmSync(listener, { force: true })
    }, 20)
    try {
      await refused('close')
      assert.equal(server.listening, false)
      assert.equal(fs.existsSync(pause), withListener)
    } finally {
      clearInterval(timer)
      fs.rmSync(listener, { force: true })
      fs.rmSync(pause, { force: true })
      if (server.listening) server.close()
    }
  }
  const missing = createServer((req, res) => {
    if (req.url === '/health') return res.end(health)
    res.writeHead(404).end(JSON.stringify({ error: 'session not found' }))
  })
  await new Promise((resolve, reject) => missing.once('error', reject).listen(Number(port), '127.0.0.1', resolve))
  try {
    for (const state of [saved, pending]) {
      fs.writeFileSync(dir + '/state.json', state)
      await assert.rejects(promisify(execFile)(process.execPath, [launcher, 'next', dir, '1']),
        error => error.code === 1 && /no active .*session.*open DIR/i.test(error.stderr))
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), state)
    }
  } finally {
    await new Promise(resolve => missing.close(resolve))
    fs.writeFileSync(dir + '/state.json', saved)
  }
  for (const command of ['next', 'exchange']) await refused(command, [], /open DIR.*retry/i)
  fs.writeFileSync(dir + '/state.json', pending)
  for (const command of ['next', 'exchange']) await refused(command, [], /open DIR.*check the conversation.*retry/i)
  assert.equal(workshop('open').url, first.url)
  assert.equal(JSON.parse(fs.readFileSync(dir + '/state.json')).receipt, 'Review updated.')
  const browser = await chromium.launch({ executablePath: process.env.CHROME })
  try {
    const page = await browser.newPage()
    await page.goto(first.url)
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
  console.log('Workshop kept the review after disconnect and closed it after recovery.')
} finally {
  if (!workshop('status').ended) workshop('close')
  fs.rmSync(temp, { recursive: true, force: true })
}
