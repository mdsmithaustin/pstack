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
  const server = createServer((req, res) => {
    if (req.method !== 'GET') {
      requests.push(req.method)
      return req.socket.destroy()
    }
    res.writeHead(200, { 'Content-Type': 'application/json', Connection: 'close' })
    res.end(health)
  })
  await new Promise((resolve, reject) => server.once('error', reject).listen(Number(port), '127.0.0.1', resolve))
  try {
    for (const command of ['close', 'reopen']) {
      await assert.rejects(promisify(execFile)(process.execPath, [launcher, command, dir], { timeout: 15000 }),
        error => error.code === 1 && error.stderr.includes(port) && /retry/i.test(error.stderr))
      assert.deepEqual(requests, [])
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
    }
  } finally {
    await new Promise(resolve => server.close(resolve))
  }
  assert.equal(workshop('open').url, first.url)
  assert.equal(workshop('close').ended, true)
  assert.equal(workshop('close').ended, true)
  console.log('Workshop kept the review after disconnect and closed it after recovery.')
} finally {
  if (!workshop('status').ended) workshop('close')
  fs.rmSync(temp, { recursive: true, force: true })
}
