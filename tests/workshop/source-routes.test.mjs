import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import test from 'node:test'

const launcher = path.resolve(import.meta.dirname, '../../skills/workshop/scripts/workshop.mjs')

test('only explicit preparation downloads the pinned target and a bad archive never falls back', (t) => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'source routes-'))
  t.after(() => fs.rmSync(home, { recursive: true, force: true }))
  const intercept = path.join(home, 'fetch.mjs')
  const log = path.join(home, 'requests')
  fs.writeFileSync(intercept, `
    import fs from 'node:fs'
    globalThis.fetch = async url => {
      fs.appendFileSync(${JSON.stringify(log)}, url + '\\n')
      return new Response('wrong bytes')
    }
  `)
  const releases = {
    'darwin-arm64': 'https://github.com/mdsmithaustin/pstack-builds/releases/download/workshop-macos-arm64-3c3cbe215/pstack-workshop-darwin-arm64.tar.gz',
    'linux-x64': 'https://github.com/mdsmithaustin/pstack-builds/releases/download/workshop-linux-x64-3c3cbe215/pstack-workshop-linux-x64.tar.gz',
    'linux-arm64': 'https://github.com/mdsmithaustin/pstack-builds/releases/download/workshop-linux-arm64-ad4a35999/pstack-workshop-linux-arm64.tar.gz',
  }
  const sourceUrl = 'https://github.com/mdsmithaustin/pstack-builds/releases/download/workshop-source-3c3cbe215/pstack-builds-3c3cbe215.tar.gz'
  for (const target of [...Object.keys(releases), 'darwin-x64', 'linux-riscv64'])
    for (const version of ['v26.13.1', 'v24.21.0']) {
      const [platform, arch] = target.split('-')
      const host = `for (const [k, value] of Object.entries(${JSON.stringify({ version, platform, arch })})) Object.defineProperty(process, k, { value })`
      const run = (...args) => execFileSync(process.execPath, [
        '--import', 'data:text/javascript,' + encodeURIComponent(host),
        '--import', intercept, launcher, ...args,
      ], { env: { HOME: home, PATH: home }, encoding: 'utf8', stdio: 'pipe' })
      const release = version === 'v26.13.1' && releases[target]
      const ready = JSON.parse(run('readiness'))
      assert.equal(ready.status, 'not-prepared')
      assert.equal(path.basename(ready.cache).startsWith('prebuilt-'), Boolean(release), target)
      assert.equal(fs.existsSync(log), false)
      if (!release) assert.throws(() => run('prepare', '--prebuilt', intercept), /native Node/)
      assert.throws(() => run('prepare'), /SHA-256/)
      const requests = fs.readFileSync(log, 'utf8').trim().split('\n')
      assert.deepEqual(requests, [release || sourceUrl], target + ' ' + version)
      assert.equal(fs.existsSync(ready.cache), false)
      fs.unlinkSync(log)
    }
})

test('the launcher refuses Node older than 24.11.0 and names the version it needs', (t) => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'old node-'))
  t.after(() => fs.rmSync(home, { recursive: true, force: true }))
  const readiness = (node) => execFileSync(process.execPath, [
    '--import', 'data:text/javascript,' + encodeURIComponent(
      `Object.defineProperty(process.versions, 'node', { value: '${node}' })`),
    launcher, 'readiness',
  ], { env: { HOME: home, PATH: home }, encoding: 'utf8', stdio: 'pipe' })
  for (const node of ['22.24.0', '24.10.0'])
    assert.throws(() => readiness(node), /Workshop needs Node 24\.11\.0 or later/, node)
  for (const node of ['24.11.0', '25.0.0', '26.13.1'])
    assert.equal(JSON.parse(readiness(node)).status, 'not-prepared', node)
})
