import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import test from 'node:test'

const retained = 'https://github.com/mdsmithaustin/pstack-builds/releases/download/ci-inputs-lavish-axi-0.1.100/lavish-axi-0.1.100.tgz'
const cases = {
  'an edited skill': { linux: false, edit: (skill) => fs.appendFileSync(path.join(skill, 'references/grilling.md'), 'changed') },
  'a lock redirected to the retained Lavish package': { linux: true, edit: (_, locked) => { locked.resolved = retained } },
  'an exact Lavish trial version matching the lock': { linux: true, edit: (_, locked, manifest) => {
    manifest.dependencies['lavish-axi'] = locked.version = '0.1.101'
  } },
  'a Lavish version the lock does not match': { linux: false, edit: (_, locked, manifest) => {
    manifest.dependencies['lavish-axi'] = '0.1.101'
  } },
}

for (const [name, { linux, edit }] of Object.entries(cases)) {
  test(name + (linux ? ' selects the source build only on Linux' : ' refuses on every release target'), (t) => {
    const home = fs.mkdtempSync(path.join(os.tmpdir(), 'source routes-'))
    t.after(() => fs.rmSync(home, { recursive: true, force: true }))
    const skill = path.join(home, 'skill')
    fs.cpSync(path.join(import.meta.dirname, '../../skills/workshop'), skill, {
      recursive: true, filter: (file) => path.basename(file) !== 'node_modules',
    })
    const installs = path.join(home, 'installs')
    fs.writeFileSync(path.join(home, 'npm'), `#!/bin/sh\necho "npm $*" >> "${installs}"\nexit 41\n`, { mode: 0o700 })
    const offline = path.join(home, 'offline.mjs')
    fs.writeFileSync(offline, 'globalThis.fetch = async () => { throw TypeError("unexpected request") }')
    const launch = (...args) => execFileSync(process.execPath, ['--import', offline, path.join(skill, 'scripts/workshop.mjs'), ...args], {
      env: { HOME: home, PATH: home }, encoding: 'utf8', stdio: 'pipe',
    })
    if (!path.basename(JSON.parse(launch('readiness')).cache).startsWith('prebuilt-'))
      return t.skip('needs a Workshop release target')
    const folder = path.join(skill, 'scripts/workshop')
    const manifest = JSON.parse(fs.readFileSync(path.join(folder, 'package.json')))
    const lock = JSON.parse(fs.readFileSync(path.join(folder, 'package-lock.json')))
    edit(skill, lock.packages['node_modules/lavish-axi'], manifest)
    fs.writeFileSync(path.join(folder, 'package.json'), JSON.stringify(manifest))
    fs.writeFileSync(path.join(folder, 'package-lock.json'), JSON.stringify(lock))
    assert.throws(() => launch('prepare', '--prebuilt', path.join(folder, 'package.json')), /matching skill/)
    if (linux && process.platform === 'linux') {
      assert.match(path.basename(JSON.parse(launch('readiness')).cache), /^[0-9a-f]{24}$/)
      assert.throws(() => launch('prepare'), /Command failed/)
      assert.equal(fs.readFileSync(installs, 'utf8'), 'npm ci --ignore-scripts --prefer-offline --no-fund --no-audit\n')
    } else {
      assert.throws(() => launch('readiness'), /matching skill/)
      assert.throws(() => launch('prepare'), /matching skill/)
      assert.equal(fs.existsSync(installs), false)
    }
  })
}
