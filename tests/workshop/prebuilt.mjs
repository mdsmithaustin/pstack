import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { createHash, randomUUID } from 'node:crypto'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { chromium } from 'playwright'

// WP-1 "Get the existing /workshop skill using our prebuilt runtime on macOS without local compilation or upstream downloads."
const home = fs.mkdtempSync(path.join(os.tmpdir(), 'Workshop home '))
const skill = path.join(home, '.agents/skills/workshop')
const dir = path.join(home, 'session')
const env = { HOME: home, TMPDIR: home, PATH: path.join(home, 'bin') }
const launch = (...args) => execFileSync('node', [path.join(skill, 'scripts/workshop.mjs'), ...args], {
  env, encoding: 'utf8', stdio: 'pipe',
}).trim()
const ready = () => JSON.parse(launch('readiness'))
const state = () => JSON.parse(fs.readFileSync(path.join(dir, 'state.json')))

try {
  fs.cpSync(path.join(import.meta.dirname, '../../skills/workshop'), skill, { recursive: true })
  fs.mkdirSync(env.PATH)
  fs.copyFileSync(process.execPath, path.join(env.PATH, 'node'))
  const source = ready()
  assert.equal(source.status, 'not-prepared')
  assert.equal(source.npm || source.mise, false)
  const cache = launch('prepare', '--prebuilt', process.argv[2])
  assert.notEqual(cache, source.cache)
  assert.equal(fs.existsSync(source.cache), false)
  assert.equal(fs.existsSync(path.join(cache, 'build.mjs')), false)
  assert.equal(ready().status, 'ready')
  assert.equal(ready().cache, cache)
  assert.equal(launch('prepare'), cache)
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
      assert.equal(digest, 'd13928fbd376790d16500d66f1b71847e854d8f1075aba39f6da26802734b62b')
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
  } finally {
    await browser.close()
    if (fs.existsSync(path.join(dir, 'state.json')) && !state().ended) launch('close', dir)
  }
  assert.throws(() => launch('prepare', '--prebuilt', path.join(dir, 'state.json')))
  fs.rmSync(cache, { recursive: true })
  assert.equal(ready().cache, cache)
  assert.equal(ready().status, 'not-prepared')
  assert.throws(() => launch('prepare'), /--prebuilt/)
  assert.throws(() => launch('reopen', dir), /--prebuilt/)
  assert.equal(launch('prepare', '--prebuilt', process.argv[2]), cache)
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
} finally {
  fs.rmSync(home, { recursive: true, force: true })
}
