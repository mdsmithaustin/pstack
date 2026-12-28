import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import test from 'node:test'
import { chromium } from 'playwright'

const launcher = path.resolve(import.meta.dirname, '../../skills/workshop/scripts/workshop.mjs')
const run = (args, env) => execFileSync(process.execPath, args, { env, stdio: 'pipe', encoding: 'utf8' })

test('Workshop and stock Lavish reuse a port without sharing Conversation settings', async t => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-coexist-'))
  const dir = path.join(home, 'review')
  t.after(() => fs.rmSync(home, { recursive: true, force: true }))
  const env = { ...process.env, XDG_CACHE_HOME: home }
  const { cache } = JSON.parse(run([launcher, 'readiness'], env))
  const workshop = (cmd, ...args) => JSON.parse(run([launcher, cmd, dir, ...args], env))
  let stockRoot = cache
  if (path.basename(cache).startsWith('prebuilt-')) {
    stockRoot = home
    env.XDG_CACHE_HOME = process.env.XDG_CACHE_HOME
    assert.equal(JSON.parse(run([launcher, 'readiness'], env)).status, 'ready',
      'Run workshop.mjs prepare --prebuilt ARCHIVE under a temporary absolute XDG_CACHE_HOME and rerun with it.')
    for (const file of ['package.json', 'package-lock.json'])
      fs.copyFileSync(path.join(path.dirname(launcher), 'workshop', file), path.join(stockRoot, file))
    execFileSync('npm', ['ci', '--ignore-scripts', '--no-audit', '--no-fund'], { cwd: stockRoot })
  }
  run([launcher, 'prepare'], env)
  const browser = await chromium.launch({ executablePath: process.env.CHROME })
  t.after(() => browser.close())
  const page = await browser.newPage()
  const toggle = page.locator('#sidebarToggle')
  const { url } = workshop('open', path.join(import.meta.dirname, 'press.json'))
  const { port } = new URL(url)
  try {
    await page.goto(url)
    await toggle.click()
    assert.equal(await toggle.getAttribute('aria-expanded'), 'false')
  } finally {
    workshop('close')
  }

  const stock = (...args) => run([path.join(stockRoot, 'node_modules/lavish-axi/dist/cli.mjs'), ...args], {
    HOME: home, PATH: process.env.PATH,
    LAVISH_AXI_PORT: port, LAVISH_AXI_HOST: '127.0.0.1', LAVISH_AXI_LINK_HOST: '127.0.0.1',
    LAVISH_AXI_STATE_DIR: path.join(home, 'stock [review]'), LAVISH_AXI_TELEMETRY: '0',
  })
  const file = path.join(home, 'draft.html')
  fs.writeFileSync(file, '<h1>Stock draft</h1>')
  const opened = stock(file, '--no-open', '--no-gate')
  try {
    // MC-1 "Force a port collision and require a safe retry or clear refusal."
    for (const cmd of ['reopen', 'close']) {
      assert.throws(() => workshop(cmd), error => {
        assert.equal(error.status, 1)
        assert.equal(error.stderr.trim(),
          `Workshop: Port ${port} is in use by another installation. Retry ${cmd} when the port is free.`)
        return true
      })
    }

    // MC-2 "Send distinct feedback to each, close and reopen them in both orders and verify neither reads, redirects or modifies the other's drafts, settings or processes."
    const [link] = opened.match(/http:\/\/127\.0\.0\.1:\d+\/session\/[a-f0-9]+/)
    await page.goto(link + '?no-gate=1')
    await toggle.waitFor()
    assert.equal(await toggle.getAttribute('aria-expanded'), 'true')
    await toggle.click()
    await toggle.click()
    assert.equal(await toggle.getAttribute('aria-expanded'), 'true')
  } finally {
    stock('stop', '--port', port)
  }

  try {
    assert.equal(workshop('reopen').url, url)
    await page.goto(url)
    await toggle.waitFor()
    assert.equal(await toggle.getAttribute('aria-expanded'), 'false')
  } finally {
    workshop('close')
  }
})
