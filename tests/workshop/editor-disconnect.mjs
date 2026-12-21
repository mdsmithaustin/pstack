import assert from 'node:assert/strict'
import { execFile, execFileSync } from 'node:child_process'
import fs from 'node:fs'
import { createServer } from 'node:http'
import os from 'node:os'
import path from 'node:path'
import { promisify } from 'node:util'

const scripts = path.resolve(import.meta.dirname, '../../skills/workshop/scripts')
const launcher = scripts + '/workshop.mjs'
const { cache } = JSON.parse(execFileSync(process.execPath, [launcher, 'readiness']))
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-disconnect-'))
const dir = temp + '/review'
const workshop = (cmd, ...args) => JSON.parse(execFileSync(process.execPath, [launcher, cmd, dir, ...args]))
const first = workshop('open', scripts + '/workshop/example.json')
const { origin, port } = new URL(first.url)
try {
  const health = await (await fetch(origin + '/health', { headers: { connection: 'close' } })).text()
  execFileSync(process.execPath, [cache + '/editor/dist/cli.mjs', 'stop', '--port', port], {
    env: { ...process.env, LAVISH_AXI_STATE_DIR: dir + '/runtime', LAVISH_AXI_HOST: '127.0.0.1' },
  })

  // On 0de983c2 a disconnected editor could leave a saved review marked ended.
  const saved = fs.readFileSync(dir + '/state.json')
  const requests = []
  const listener = dir + '/listener.json'
  async function refused(command, expected = []) {
    await assert.rejects(promisify(execFile)(process.execPath, [launcher, command, dir], { timeout: 15000 }),
      error => error.code === 1 && error.stderr.includes(port) && /retry/i.test(error.stderr))
    assert.deepEqual(requests.splice(0), expected)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
  }
  const verified = new WeakSet()
  let partial = false
  let status = 200
  let disappear = false
  const server = createServer((req, res) => {
    if (req.method !== 'GET') {
      requests.push([req.method, req.url, verified.has(req.socket)])
      if (!partial) return req.socket.destroy()
      res.writeHead(200, { 'Content-Type': 'application/json' })
      res.write('{"status":', () => setTimeout(() => req.socket.resetAndDestroy(), 50))
      return
    }
    if (disappear) server.close()
    verified.add(req.socket)
    res.writeHead(status, { 'Content-Type': 'application/json', Connection: partial ? 'keep-alive' : 'close' })
    res.end(health)
  })
  const listen = () => new Promise((resolve, reject) => server.once('error', reject).listen(Number(port), '127.0.0.1', resolve))
  await listen()
  try {
    for (const command of ['close', 'reopen']) await refused(command)
    partial = true
    for (const command of ['open', 'reopen', 'close']) {
      const endpoint = command === 'close' ? '/shutdown' : '/api/sessions'
      await refused(command, [['POST', endpoint, true]])
    }
    partial = false
    status = 503
    fs.writeFileSync(listener, JSON.stringify({ pid: process.pid }))
    for (const command of ['open', 'reopen']) await refused(command)
  } finally {
    fs.rmSync(listener, { force: true })
    await new Promise(resolve => server.close(resolve))
  }
  status = 200
  disappear = true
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
  assert.equal(workshop('open').url, first.url)
  assert.equal(workshop('close').ended, true)
  assert.equal(workshop('close').ended, true)
  console.log('Workshop kept the review after disconnect and closed it after recovery.')
} finally {
  if (!workshop('status').ended) workshop('close')
  fs.rmSync(temp, { recursive: true, force: true })
}
