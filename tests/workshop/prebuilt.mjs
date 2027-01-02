import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { createHash, randomUUID } from 'node:crypto'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { chromium } from 'playwright'

// WP-1 "Get the existing /workshop skill using our prebuilt runtime on macOS without local compilation or upstream downloads."
// LW-3 "Stay laser-focused on getting /workshop running without local compilation or upstream Lavish access."
const releases = {
  'darwin-arm64': {
    url: 'https://github.com/mdsmithaustin/pstack-builds/releases/download/workshop-macos-arm64-0800fd82a/pstack-workshop-darwin-arm64.tar.gz',
    digest: '08b831dcc9fe43e9ec04e4c43215e96b293a41805d95e8d2cab04d021ca9547c',
  },
  'linux-x64': {
    url: 'https://github.com/mdsmithaustin/pstack-builds/releases/download/workshop-linux-x64-0800fd82a/pstack-workshop-linux-x64.tar.gz',
    digest: '72dc377577f99ce682fd6ebb022cee449e548e847e544f68903450081a6f7786',
  },
  'linux-arm64': {
    url: 'https://github.com/mdsmithaustin/pstack-builds/releases/download/workshop-linux-arm64-0800fd82a/pstack-workshop-linux-arm64.tar.gz',
    digest: '2843f7dbe6b7214a3d4b8bc3d06cfaa80fcec238cec2b55904ce93ef13f6368b',
  },
}
const release = process.version === 'v26.13.1' && releases[process.platform + '-' + process.arch]
if (!release) {
  if (process.argv[2]) throw Error('Use the matching Workshop release platform and Node 26.13.1.')
  console.log('Source build target. Run the installed prebuilt check on Apple silicon, Linux x64 or Linux ARM64 with Node 26.13.1.')
  process.exit(0)
}
const { url, digest: archiveDigest } = release
const home = fs.mkdtempSync(path.join(os.tmpdir(), 'Workshop home '))
const skill = path.join(home, '.agents/skills/workshop')
const dir = path.join(home, 'session')
const env = { HOME: home, TMPDIR: home, PATH: path.join(home, 'bin') }
const requests = path.join(home, 'requests')
const intercept = path.join(home, 'release.mjs')
const launch = (...args) => execFileSync('node', ['--import', intercept, path.join(skill, 'scripts/workshop.mjs'), ...args], {
  env, encoding: 'utf8', stdio: 'pipe',
}).trim()
const ready = () => JSON.parse(launch('readiness'))
const state = () => JSON.parse(fs.readFileSync(path.join(dir, 'state.json')))

try {
  fs.cpSync(path.join(import.meta.dirname, '../../skills/workshop'), skill, { recursive: true })
  fs.mkdirSync(env.PATH)
  fs.copyFileSync(process.execPath, path.join(env.PATH, 'node'))
  fs.writeFileSync(intercept, `
    import fs from 'node:fs'
    globalThis.fetch = async url => {
      fs.appendFileSync(${JSON.stringify(requests)}, String(url) + '\\n')
      if (!process.env.RESPONSE) return new Response(null, { status: 404 })
      return new Response(fs.readFileSync(process.env.RESPONSE))
    }
  `)
  const cold = ready()
  assert.equal(cold.status, 'not-prepared')
  assert.equal(cold.npm || cold.mise, false)
  assert.equal(path.basename(cold.cache), 'prebuilt-' + archiveDigest)
  assert.throws(() => launch('reopen', dir), /workshop.mjs prepare/)
  assert.equal(fs.existsSync(requests), false)
  assert.throws(() => launch('prepare'), /404.*--prebuilt/)
  env.RESPONSE = intercept
  assert.throws(() => launch('prepare'), /SHA-256/)
  assert.equal(ready().status, 'not-prepared')
  const archive = process.argv[2] || path.join(home, 'runtime.tar.gz')
  if (!process.argv[2]) {
    const response = await fetch(url)
    assert.ok(response.ok, 'Workshop release download failed: ' + response.status)
    fs.writeFileSync(archive, Buffer.from(await response.arrayBuffer()))
  }
  env.RESPONSE = archive
  const cache = launch('prepare')
  delete env.RESPONSE
  assert.equal(cache, cold.cache)
  assert.equal(fs.existsSync(path.join(cache, 'build.mjs')), false)
  assert.equal(ready().status, 'ready')
  assert.equal(ready().cache, cache)
  assert.equal(launch('prepare'), cache)
  const refs = path.join(skill, 'references')
  const { check } = await import(path.join(cache, 'patches.mjs'))
  const { design } = JSON.parse(fs.readFileSync(path.join(refs, 'example.json')))
  const format = fs.readFileSync(path.join(refs, 'workshop-design.md'), 'utf8')
  const experiment = JSON.parse(format.split('```json')[1].split('```')[0])
  check({ ...check(design), experiments: [experiment], focus: experiment.id })
  const browser = await chromium.launch({ executablePath: process.env.CHROME })
  const edit = 'Confirm the print deadline ' + randomUUID()
  try {
    for (const cmd of ['open', 'reopen']) {
      const page = await browser.newPage()
      const args = cmd === 'open' ? [path.join(import.meta.dirname, 'press.json')] : []
      const url = new URL(JSON.parse(launch(cmd, dir, ...args)).url)
      assert.equal(url.hostname, '127.0.0.1')
      const client = page.waitForResponse(new URL('/chrome-client.js', url).href)
      await page.goto(url.href)
      const digest = createHash('sha256').update(await (await client).body()).digest('hex')
      assert.equal(digest, '227784d29c3cfce7cfde1ef424e8696338af8ea9c8927f2f9e8442211ffe2d35')
      const frame = page.frameLocator('#artifact')
      const editor = frame.locator('.ProseMirror')
      await editor.waitFor()
      if (cmd === 'open') {
        await frame.getByRole('button', { name: 'Markdown', exact: true }).click()
        const source = frame.getByLabel('Markdown source')
        await source.fill((await source.inputValue()) + '\n\n' + edit)
        await frame.getByRole('button', { name: 'Save draft', exact: true }).click()
        await frame.locator('.brief-actions').getByText('Draft v2').waitFor()
        assert.ok(state().brief.includes(edit))
      } else {
        await editor.getByText(edit, { exact: true }).click({ trial: true })
      }
      await page.close()
      launch('close', dir)
      assert.equal(state().ended, true)
      console.log(cmd, 'served', digest, 'and closed with', edit)
    }
    const method = path.join(refs, 'grilling.md')
    const original = fs.readFileSync(path.join(cache, 'grilling.md'), 'utf8')
    fs.appendFileSync(method, '\nTest method ' + randomUUID())
    assert.equal(launch('prepare'), cache)
    const prompt = path.join(home, 'prompt')
    fs.writeFileSync(path.join(env.PATH, 'codex'), `#!/usr/bin/env node
      const fs = require('node:fs')
      fs.writeFileSync(${JSON.stringify(prompt)}, fs.readFileSync(0))
      console.log(JSON.stringify({kind:'review', summary:'Review the deadline.'}))
    `, { mode: 0o700 })
    const interview = path.join(home, 'interview')
    const info = JSON.parse(launch('open', interview, path.join(import.meta.dirname, 'waitlist.json'), '--harness', 'codex'))
    try {
      const page = await browser.newPage()
      await page.goto(info.url)
      const frame = page.frameLocator('#artifact')
      for (const name of ['Keep waitlist priority', 'Next question →', 'Honor the original deadline', 'Review answers →', 'Send answers'])
        await frame.getByRole('button', { name, exact: true }).first().click()
      await page.locator('#chatLog').getByText('Review the deadline.', { exact: false }).first().waitFor({ timeout: 12000 })
      assert.ok(fs.readFileSync(prompt, 'utf8').includes(fs.readFileSync(method, 'utf8')))
      assert.equal(fs.readFileSync(path.join(cache, 'grilling.md'), 'utf8'), original)
    } finally {
      launch('close', interview)
    }
  } finally {
    await browser.close()
    if (fs.existsSync(path.join(dir, 'state.json')) && !state().ended) launch('close', dir)
  }
  assert.throws(() => launch('prepare', '--prebuilt', path.join(dir, 'state.json')))
  fs.rmSync(cache, { recursive: true })
  assert.equal(ready().cache, cache)
  assert.equal(ready().status, 'not-prepared')
  assert.throws(() => launch('reopen', dir), /workshop.mjs prepare/)
  assert.equal(launch('prepare', '--prebuilt', archive), cache)
  assert.equal(ready().status, 'ready')
  const style = path.join(cache, 'walkthrough.css')
  fs.renameSync(style, style + '.saved')
  assert.deepEqual(ready().missing, ['walkthrough.css'])
  assert.throws(() => launch('reopen', dir), /cache incomplete/)
  assert.throws(() => launch('prepare'), /cache incomplete/)
  fs.renameSync(style + '.saved', style)
  const manifest = 'node_modules/@toon-format/toon/package.json'
  const file = path.join(cache, manifest)
  fs.renameSync(file, file + '.saved')
  assert.deepEqual(ready().missing, [manifest])
  assert.throws(() => launch('reopen', dir), /cache incomplete/)
  assert.throws(() => launch('prepare'), /cache incomplete/)
  fs.renameSync(file + '.saved', file)
  fs.unlinkSync(path.join(cache, 'session.mjs'))
  assert.deepEqual(ready().missing, ['session.mjs'])
  assert.throws(() => launch('reopen', dir))
  assert.throws(() => launch('prepare'))
  assert.deepEqual(fs.readFileSync(requests, 'utf8').trim().split('\n'), [url, url, url])
  console.log('Verified one release request per cold prepare and offline reuse.')
} finally {
  fs.rmSync(home, { recursive: true, force: true })
}
