import { stopFixture, withReview } from './fixture.mjs'
import assert from 'node:assert/strict'
import { execFileSync, spawnSync } from 'node:child_process'
import fs from 'node:fs'
import { createRequire } from 'node:module'
import os from 'node:os'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { chromium } from 'playwright'

const scripts = path.resolve(import.meta.dirname, '../../skills/workshop/scripts')
const launcher = scripts + '/workshop.mjs'
const { cache } = JSON.parse(execFileSync(process.execPath, [launcher, 'readiness']))
const stock = process.argv[2] || cache + '/node_modules/lavish-axi/dist/cli.mjs'
const { decode } = createRequire(cache + '/package.json')('@toon-format/toon')
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-port-'))
const dir = path.resolve(temp, 'review')
const env = {
  ...process.env,
  LAVISH_AXI_STATE_DIR: temp + '/stock',
  LAVISH_AXI_HOST: '127.0.0.1',
  LAVISH_AXI_LINK_HOST: '127.0.0.1',
  LAVISH_AXI_NO_OPEN: '1',
  LAVISH_AXI_TELEMETRY: '0',
}
const options = { env, encoding: 'utf8', timeout: 20000 }
const workshop = (cmd, ...args) => JSON.parse(execFileSync(process.execPath, [launcher, cmd, dir, ...args], options))
const lavish = (...args) => decode(execFileSync(process.execPath, [stock, ...args], options))

const first = workshop('open', scripts + '/workshop/example.json')
const { port, origin } = new URL(first.url)
async function processId(server = origin) {
  const response = await fetch(server + '/health', {
    headers: { connection: 'close' },
    signal: AbortSignal.timeout(3000),
  })
  const { process_id } = await response.json()
  assert.ok(process_id)
  return process_id
}
function checkSequence(expected) {
  const html = fs.readFileSync(dir + '/site/index.html', 'utf8')
  const payload = html.match(/<script[^>]* id="payload">([^<]+)<\/script>/)[1]
  assert.equal(JSON.parse(payload).sequence, expected)
  assert.equal(JSON.parse(fs.readFileSync(dir + '/site/snapshot.json')).sequence, expected)
  assert.equal(JSON.parse(fs.readFileSync(dir + '/state.json')).sequence, expected)
}
async function reuse(active) {
  const editor = await processId()
  for (const cmd of ['open', 'reopen']) {
    if (active) fs.utimesSync(dir + '/listener.json', new Date(), new Date())
    assert.equal(workshop(cmd).url, first.url)
    if (active) assert.deepEqual(fs.readFileSync(dir + '/state.json'), active, cmd)
    assert.equal(await processId(), editor)
  }
}
await withReview(temp, dir, first.url, () => workshop('close'), async () => {
  const original = await processId()
  assert.throws(() => stopFixture(cache, env.LAVISH_AXI_STATE_DIR, port),
    error => /another PStack Workshop installation/.test(error.stdout))
  assert.equal(await processId(), original)
  const edit = temp + '/edit.json'
  const title = 'Workshop draft'
  fs.writeFileSync(edit, JSON.stringify({ key: first.key, changes: [['/title', title]], reply: 'Review this.' }))
  const draft = workshop('revise', edit)
  await reuse()
  workshop('close')
  const saved = fs.readFileSync(dir + '/state.json')
  env.LAVISH_AXI_PORT = port
  const file = temp + '/stock.html'
  fs.writeFileSync(file, '<!doctype html><title>Stock</title><h1>Stock</h1>')
  const refuse = (cmd, ...flags) => {
    const result = spawnSync(process.execPath, [...flags, launcher, cmd, dir], options)
    assert.equal(result.status, 1, result.stderr)
    assert.match(result.stderr, new RegExp(`port ${port} is in use`, 'i'))
    assert.match(result.stderr, /retry|try again/i)
  }
  const denyRead = pathToFileURL(path.join(temp, 'deny-read.mjs'))
  fs.writeFileSync(denyRead, `
    import fs from 'node:fs'
    import path from 'node:path'
    const read = fs.readFileSync
    fs.readFileSync = (file, ...args) => {
      if (typeof file === 'string' && path.basename(file) === 'session.lock') throw Error('Lock read denied')
      return read(file, ...args)
    }
  `)
  function checkDiscovery(occupied) {
    const page = fs.readFileSync(dir + '/site/index.html')
    const snapshot = fs.readFileSync(dir + '/site/snapshot.json')
    for (const [name, contents, error, flags] of [
      ['listener.json', '{', /JSON/i, []],
      ['session.lock', String(process.pid), /Lock read denied/, ['--import', denyRead.href]],
    ]) {
      const record = path.join(dir, name)
      fs.writeFileSync(record, contents, { flag: 'wx' })
      try {
        for (const cmd of ['open', 'reopen', 'close']) {
          if (occupied) refuse(cmd, ...flags)
          else {
            const result = spawnSync(process.execPath, [...flags, launcher, cmd, dir], options)
            assert.equal(result.status, 1, result.stderr)
            assert.match(result.stderr, error)
          }
          assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
          assert.equal(fs.readFileSync(record, 'utf8'), contents)
          assert.deepEqual(fs.readFileSync(dir + '/site/index.html'), page)
          assert.deepEqual(fs.readFileSync(dir + '/site/snapshot.json'), snapshot)
        }
      } finally {
        fs.unlinkSync(record)
      }
    }
  }
  const race = pathToFileURL(path.join(temp, 'race.mjs'))
  const stockHealth = temp + '/stock-health.json'
  const probe = `const response = await fetch('http://127.0.0.1:' + process.env.LAVISH_AXI_PORT + '/health', { signal: AbortSignal.timeout(3000) })
    process.stdout.write(await response.text())`
  fs.writeFileSync(race, `
    import child from 'node:child_process'
    import fs from 'node:fs'
    import { syncBuiltinESMExports } from 'node:module'
    const exec = child.execFileSync
    child.execFileSync = (...args) => {
      process.env.LAVISH_AXI_PORT = args[2].env.LAVISH_AXI_PORT
      exec(process.execPath, ${JSON.stringify([stock, file, '--no-open', '--no-gate'])})
      const health = exec(process.execPath, ['--input-type=module', '-e', ${JSON.stringify(probe)}])
      fs.writeFileSync(${JSON.stringify(stockHealth)}, health, { flag: 'wx' })
      return exec(...args)
    }
    syncBuiltinESMExports()
  `)
  async function raceOnSavedPort(cmd, before) {
    try {
      refuse(cmd, '--import', race.href)
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), before)
      checkSequence(JSON.parse(before).sequence)
      assert.equal(await processId(), JSON.parse(fs.readFileSync(stockHealth)).process_id)
    } finally {
      stopFixture(cache, env.LAVISH_AXI_STATE_DIR, port)
    }
    fs.unlinkSync(stockHealth)
  }
  await raceOnSavedPort('reopen', saved)
  await raceOnSavedPort('close', saved)
  fs.unlinkSync(dir + '/site/index.html')
  await raceOnSavedPort('reopen', saved)
  const fresh = path.resolve(temp, 'fresh')
  let freshPort
  try {
    const startup = spawnSync(process.execPath, [
      '--import', race.href, launcher, 'open', fresh, scripts + '/workshop/example.json',
    ], options)
    freshPort = String(JSON.parse(fs.readFileSync(fresh + '/state.json')).port)
    assert.equal(startup.status, 1, startup.stderr)
    assert.match(startup.stderr, /Command failed/)
    assert.ok(startup.stderr.includes(fresh + '/site/index.html'))
    assert.doesNotMatch(startup.stderr, /retry this command/i)
    assert.equal(await processId('http://127.0.0.1:' + freshPort), JSON.parse(fs.readFileSync(stockHealth)).process_id)
  } finally {
    if (freshPort) stopFixture(cache, env.LAVISH_AXI_STATE_DIR, freshPort)
  }
  fs.unlinkSync(stockHealth)
  try {
    const { session } = lavish(file, '--no-open', '--no-gate')
    assert.equal(new URL(session.url).origin, origin)
    const stockId = await processId()
    const browser = await chromium.launch({ executablePath: process.env.CHROME })
    try {
      const page = await browser.newPage()
      await page.goto(session.url)
      const input = page.locator('#chatInput')
      await input.fill('Unsent stock draft')
      checkDiscovery(true)
      refuse('reopen')
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), saved)
      assert.equal(await processId(), stockId)
      assert.equal(await input.inputValue(), 'Unsent stock draft')
    } finally {
      await browser.close()
    }
  } finally {
    stopFixture(cache, env.LAVISH_AXI_STATE_DIR, port)
  }
  checkDiscovery(false)
  const resumed = workshop('reopen')
  assert.equal(resumed.url, first.url)
  assert.equal(resumed.key, draft.key)
  assert.equal(resumed.proposal, true)
  assert.equal(JSON.parse(fs.readFileSync(resumed.design)).title, title)
  const listener = dir + '/listener.json'
  fs.writeFileSync(listener, JSON.stringify({ pid: process.pid }))
  try {
    const page = dir + '/site/index.html'
    const editor = await processId()
    for (const cmd of ['open', 'reopen']) {
      const previous = JSON.parse(fs.readFileSync(dir + '/state.json')).sequence
      fs.unlinkSync(page)
      assert.equal(workshop('status').listener.pid, process.pid)
      assert.equal(fs.existsSync(page), false)
      const recovered = workshop(cmd)
      const next = JSON.parse(fs.readFileSync(dir + '/state.json')).sequence
      assert.ok(next > previous)
      checkSequence(next)
      assert.equal(recovered.url, first.url)
      assert.equal(recovered.key, draft.key)
      assert.equal(recovered.listener.pid, process.pid)
      assert.match(fs.readFileSync(page, 'utf8'), /<title>PStack Workshop<\/title>/)
      assert.equal((await fetch(first.url, { headers: { connection: 'close' } })).status, 200)
      assert.equal(await processId(), editor)
    }
    const active = fs.readFileSync(dir + '/state.json')
    await reuse(active)
    stopFixture(cache, dir + '/runtime', port)
    assert.deepEqual(fs.readFileSync(dir + '/state.json'), active, 'stop')
    for (const cmd of ['open', 'reopen']) {
      fs.unlinkSync(page)
      await raceOnSavedPort(cmd, active)
    }
    try {
      lavish(file, '--no-open', '--no-gate')
      const stockId = await processId()
      assert.equal(workshop('status').listener.pid, process.pid)
      assert.equal(await processId(), stockId)
      for (const cmd of ['open', 'reopen']) {
        refuse(cmd)
        assert.equal(await processId(), stockId)
      }
      assert.deepEqual(fs.readFileSync(dir + '/state.json'), active)
      const state = JSON.parse(active)
      state.pending = { key: draft.key, model: state.draft, feedback: [{ prompt: 'Review this' }], outcomes: [] }
      const pending = Buffer.from(JSON.stringify(state))
      fs.writeFileSync(dir + '/state.json', pending)
      try {
        refuse('close')
        assert.equal(fs.existsSync(dir + '/pause'), false)
        fs.unlinkSync(listener)
        refuse('close')
        assert.deepEqual(fs.readFileSync(dir + '/state.json'), pending)
        assert.equal(await processId(), stockId)
      } finally {
        fs.writeFileSync(listener, JSON.stringify({ pid: process.pid }))
        fs.writeFileSync(dir + '/state.json', active)
      }
    } finally {
      stopFixture(cache, env.LAVISH_AXI_STATE_DIR, port)
    }
    assert.equal(workshop('open').url, first.url)
    assert.equal((await fetch(first.url, { headers: { connection: 'close' } })).status, 200)
  } finally {
    fs.unlinkSync(listener)
  }
  console.log('Workshop refused the occupied port, preserved both drafts and reopened the same review.')
})
