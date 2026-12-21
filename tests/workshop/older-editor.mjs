import assert from 'node:assert/strict'
import { execFile, execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import fs from 'node:fs'
import { createServer } from 'node:http'
import os from 'node:os'
import path from 'node:path'
import { promisify } from 'node:util'
import { pathToFileURL } from 'node:url'

const launcher = path.resolve(import.meta.dirname, '../../skills/workshop/scripts/workshop.mjs')
const { cache } = JSON.parse(execFileSync(process.execPath, [launcher, 'readiness']))
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-older-'))
const stateId = createHash('sha256').update(fs.realpathSync(dir) + '/state.json').digest('hex').slice(0, 16)
const page = dir + '/index.html'
fs.writeFileSync(page, '<!doctype html><title>Review</title>')
const stub = dir + '/process.mjs'
fs.writeFileSync(stub, `
  import child from 'node:child_process'
  import { syncBuiltinESMExports } from 'node:module'
  child.spawnSync = name => ({ status: 0, stdout: name === 'lsof' ? '12345' : 'lavish-axi' })
  child.spawn = () => { throw Error('Cannot start a replacement') }
  process.kill = () => process.exit(99)
  syncBuiltinESMExports()
`)

// R-5 "Send distinct feedback to each, close and reopen them in both orders and verify neither reads, redirects or modifies the other's drafts, settings or processes."
let shutdown = false
const server = createServer((req, res) => {
  if (req.url === '/shutdown') shutdown = true
  res.end(JSON.stringify({ app: 'lavish-axi', version: '0.1.1', state_id: shutdown ? 'other' : stateId }))
})
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
try {
  const port = String(server.address().port)
  const env = {
    LAVISH_AXI_PORT: port, LAVISH_AXI_HOST: '127.0.0.1', LAVISH_AXI_STATE_DIR: dir,
    WORKSHOP_STATE_ID: stateId, LAVISH_AXI_NO_OPEN: '1', LAVISH_AXI_TELEMETRY: '0',
  }
  for (const args of [['stop', '--port', port], [page, '--reopen']]) {
    shutdown = false
    const command = ['--import', pathToFileURL(stub).href, cache + '/editor-transport.mjs', ...args]
    await assert.rejects(promisify(execFile)(process.execPath, command, { env, timeout: 15000 }),
      error => error.code === 74)
    assert.ok(shutdown)
  }
  console.log('Older editor lifecycle checks passed.')
} finally {
  server.close()
  fs.rmSync(dir, { recursive: true, force: true })
}
