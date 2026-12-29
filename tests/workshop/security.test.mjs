import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import test from 'node:test'

const launcher = path.resolve(import.meta.dirname, '../../skills/workshop/scripts/workshop.mjs')

function fixture(t, { sourceBuild = false } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'private workshop-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const env = { PATH: dir, XDG_CACHE_HOME: dir, UNRELATED_SECRET: 'private' }
  const log = path.join(dir, 'calls')
  const stub = (name) => fs.writeFileSync(path.join(dir, name), `#!/bin/sh
echo "$0 $*:$UNRELATED_SECRET" >> "${log}"
exit 41
`, { mode: 0o700 })
  const options = []
  if (sourceBuild) {
    const revision = 'a'.repeat(40)
    const folder = 'pstack-builds-' + revision + '/workshop/app'
    fs.mkdirSync(path.join(dir, folder), { recursive: true })
    fs.writeFileSync(path.join(dir, folder, 'package.json'), '{}')
    fs.chmodSync(path.join(dir, folder, 'package.json'), 0o664)
    const archive = execFileSync('/usr/bin/tar', ['-czf', '-', folder], { cwd: dir })
    const digest = createHash('sha256').update(archive).digest('hex')
    const fixture = path.join(dir, 'source.mjs')
    fs.writeFileSync(fixture, `
      Object.defineProperty(process, 'version', { value: 'v24.21.0' })
      globalThis.fetch = async () => new Response(Buffer.from('${archive.toString('base64')}', 'base64'))
    `)
    const tool = path.join(dir, 'scripts/workshop.mjs')
    fs.mkdirSync(path.dirname(tool))
    fs.mkdirSync(path.join(dir, 'references'))
    fs.writeFileSync(path.join(dir, 'references/grilling.md'), 'test')
    fs.chmodSync(path.join(dir, 'references/grilling.md'), 0o664)
    const source = fs.readFileSync(launcher, 'utf8')
    fs.writeFileSync(tool, source.replace(/const source = \{[^}]+\}/, 'const source = ' + JSON.stringify({ revision, digest })))
    options.push('--import', fixture, tool)
  } else options.push(launcher)
  const run = (...args) => execFileSync(process.execPath, [...options, ...args], {
    env, encoding: 'utf8', stdio: 'pipe',
  })
  return { dir, log, stub, run }
}

test('only explicit preparation can install packages or build the editor', (t) => {
  const { dir, log, stub, run } = fixture(t)
  stub('npm')
  stub('mise')
  const initial = fs.readdirSync(dir)
  assert.equal(JSON.parse(run('readiness')).status, 'not-prepared')
  for (const cmd of ['open', 'status', 'watch', 'sync', 'close'])
    assert.throws(() => run(cmd, dir), /workshop.mjs prepare/)
  assert.throws(() => run('prepare', dir), /Usage/)
  assert.equal(fs.existsSync(log), false)
  assert.deepEqual(fs.readdirSync(dir), initial)
})

for (const tools of [['npm'], ['mise'], ['mise', 'npm']]) {
  test('locked install with ' + tools.join(' and ') + ' on PATH', (t) => {
    const { dir, log, stub, run } = fixture(t, { sourceBuild: true })
    tools.forEach(stub)
    const ready = JSON.parse(run('readiness'))
    assert.equal(ready.mise, tools.includes('mise'))
    assert.equal(ready.npm, tools.includes('npm'))
    assert.equal(fs.existsSync(log), false)
    assert.throws(() => run('prepare'), /Command failed/)
    const expected = ready.mise ? 'mise exec -- npm' : 'npm'
    assert.equal(fs.readFileSync(log, 'utf8'),
      dir + '/' + expected + ' ci --ignore-scripts --prefer-offline --no-fund --no-audit:\n')
    assert.deepEqual(fs.readdirSync(path.dirname(ready.cache)), [])
  })
}

test('source preparation keeps shared inputs private in the build directory', (t) => {
  const { dir, log, run } = fixture(t, { sourceBuild: true })
  fs.writeFileSync(path.join(dir, 'npm'), `#!/bin/sh
exec "${process.execPath}" - <<'JS'
const fs = require('node:fs')
const modes = ['package.json', 'grilling.md'].map(file => fs.statSync(file).mode & 0o022)
fs.writeFileSync(${JSON.stringify(log)}, JSON.stringify(modes))
process.exit(41)
JS
`, { mode: 0o700 })
  assert.throws(() => run('prepare'), /Command failed/)
  assert.deepEqual(JSON.parse(fs.readFileSync(log)), [0, 0])
})

test('preparation refuses a redirected cache before launching any installer', (t) => {
  const { dir, log, stub, run } = fixture(t)
  stub('npm')
  const other = path.join(dir, 'other')
  fs.mkdirSync(other)
  fs.symlinkSync(other, path.join(dir, 'pstack'), 'dir')
  assert.throws(() => run('prepare'), /private cache/)
  assert.equal(fs.existsSync(log), false)
  assert.deepEqual(fs.readdirSync(other), [])
})

test('inspection and launch refuse a writable build directory', (t) => {
  const { run } = fixture(t)
  const { cache } = JSON.parse(run('readiness'))
  fs.mkdirSync(cache, { recursive: true })
  fs.chmodSync(cache, 0o777)
  for (const args of [['readiness'], ['status', 'example'], ['prepare']])
    assert.throws(() => run(...args), /private cache/)
})

test('check every directory leading to cached editor and dependency files', (t) => {
  const { dir, run } = fixture(t)
  const { cache } = JSON.parse(run('readiness'))
  const external = path.join(dir, 'external')
  fs.mkdirSync(external)
  for (const name of ['editor', 'editor/dist', 'node_modules/@toon-format/toon/dist']) {
    const folder = path.join(cache, name)
    fs.mkdirSync(path.dirname(folder), { recursive: true })
    fs.symlinkSync(external, folder, 'dir')
    assert.throws(() => run('readiness'), /private cache/)
    fs.unlinkSync(folder)
    fs.mkdirSync(folder)
    fs.chmodSync(folder, 0o777)
    assert.throws(() => run('status', 'example'), /private cache/)
    fs.chmodSync(folder, 0o700)
  }
  assert.equal(JSON.parse(run('readiness')).status, 'incomplete')
})
