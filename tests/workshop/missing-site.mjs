import assert from 'node:assert/strict'
import { execFileSync, spawnSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const scripts = path.resolve(import.meta.dirname, '../../skills/workshop/scripts')
const launcher = scripts + '/workshop.mjs'
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-missing-site-'))
const dir = temp + '/review'
const file = dir + '/site/index.html'
function request(url) {
  return fetch(url, { headers: { connection: 'close' }, signal: AbortSignal.timeout(3000) })
}
function workshop(cmd, ...args) {
  return JSON.parse(execFileSync(process.execPath, [launcher, cmd, dir, ...args]))
}

// Repeating close on de91fa59 reported only a failed command when Lavish took the saved port.
async function checkCollision(url) {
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
  lavish(html, '--no-open', '--no-gate')
  try {
    const id = await processId()
    assert.ok(id)
    for (const cmd of ['close', 'reopen']) {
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
}

// de91fa59 could not resume after publication saved state.json but missed site/index.html.
const first = workshop('open', scripts + '/workshop/example.json')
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
} finally {
  if (!workshop('status').ended) workshop('close')
  fs.rmSync(temp, { recursive: true, force: true })
}
