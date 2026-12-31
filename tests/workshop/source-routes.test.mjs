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
  for (const version of ['v26.13.1', 'v24.21.0']) {
    const run = (...args) => execFileSync(process.execPath, [
      '--import', 'data:text/javascript,Object.defineProperty(process,"version",{value:"' + version + '"})',
      '--import', intercept, launcher, ...args,
    ], { env: { HOME: home, PATH: home }, encoding: 'utf8', stdio: 'pipe' })
    const prebuilt = version === 'v26.13.1' && ['darwin-arm64', 'linux-x64'].includes(process.platform + '-' + process.arch)
    const ready = JSON.parse(run('readiness'))
    assert.equal(ready.status, 'not-prepared')
    assert.equal(path.basename(ready.cache).startsWith('prebuilt-'), prebuilt)
    assert.equal(fs.existsSync(log), false)
    if (!prebuilt) assert.throws(() => run('prepare', '--prebuilt', intercept), /native Node/)
    assert.throws(() => run('prepare'), /SHA-256/)
    const requests = fs.readFileSync(log, 'utf8').trim().split('\n')
    const expected = prebuilt
      ? process.platform === 'darwin'
        ? 'https://github.com/mdsmithaustin/pstack-builds/releases/download/workshop-macos-arm64-3c3cbe215/pstack-workshop-darwin-arm64.tar.gz'
        : 'https://github.com/mdsmithaustin/pstack-builds/releases/download/workshop-linux-x64-3c3cbe215/pstack-workshop-linux-x64.tar.gz'
      : 'https://github.com/mdsmithaustin/pstack-builds/releases/download/workshop-source-3c3cbe215/pstack-builds-3c3cbe215.tar.gz'
    assert.deepEqual(requests, [expected])
    assert.equal(fs.existsSync(ready.cache), false)
    fs.unlinkSync(log)
  }
})
