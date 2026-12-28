import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { createHash, randomUUID } from 'node:crypto'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { chromium } from 'playwright'

const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'Workshop package '))
const root = path.join(temp, 'pstack-workshop')
const read = (name) => fs.readFileSync(path.join(root, name))
const digest = (bytes) => createHash('sha256').update(bytes).digest('hex')
const env = { HOME: path.join(temp, 'home'), TMPDIR: temp, PATH: path.join(temp, 'bin') }
const launch = (cmd) => execFileSync('node', ['workshop.mjs', cmd], { cwd: root, env, encoding: 'utf8' }).trim()

try {
  // WM-1 "Build the complete `pstack-workshop` runtime on native macOS arm64 with Node 26.13.1 from reviewed, merged source."
  // WM-2 "Record the macOS version and Node ABI."
  // WM-3 "Use the existing source recipe without the published Lavish archive or prior editor output."
  execFileSync('tar', ['-xzf', process.argv[2], '-C', temp])
  const report = JSON.parse(read('editor-build.json'))
  assert.equal(report.os_baseline, execFileSync('sw_vers', ['-productVersion'], { encoding: 'utf8' }).trim())
  assert.equal(process.platform, 'darwin')
  assert.equal(process.arch, 'arm64')
  assert.equal(process.version, 'v26.13.1')
  assert.equal(report.toolchain.abi, process.versions.modules)
  assert.equal(report.toolchain.node, process.version)
  assert.equal(report.toolchain.os, process.platform)
  assert.equal(report.toolchain.arch, process.arch)
  assert.equal(report.patch_sha256, digest(fs.readFileSync(path.join(import.meta.dirname, '../../tools/workshop.patch'))))
  for (const [file, entry] of Object.entries(report.files)) {
    assert.equal(digest(read('runtime/editor/dist/' + file)), entry.sha256)
  }

  // WM-4 "Include the launcher, modules, runtime dependencies, assets, grilling reference and notices."
  // WM-5 "Keep skills in PStack."
  // WM-6 "Supply a short local run procedure and a sample brief."
  for (const file of ['assets/NOTICE.txt', 'assets/mermaid.min.js', 'grilling.md', 'editor/LICENSE', 'editor/THIRD-PARTY-NOTICES.md']) {
    assert.ok(read('runtime/' + file).length)
  }
  for (const file of ['build.mjs', 'node_modules/esbuild', 'node_modules/@esbuild']) {
    assert.equal(fs.existsSync(path.join(root, 'runtime', file)), false, file)
  }
  assert.deepEqual(fs.globSync('**/SKILL.md', { cwd: root }), [])
  assert.match(read('README.md').toString(), /node workshop.mjs open/)
  assert.deepEqual(JSON.parse(read('sample.json')), JSON.parse(fs.readFileSync(path.join(import.meta.dirname, 'press.json'))))

  // WM-7 "A second person can unpack the archive in a fresh native macOS arm64 environment with Node, no npm, pnpm, prepared cache or external network."
  // WM-8 "They open the sample in the browser, edit the brief, save, close, reopen and see that edit."
  fs.mkdirSync(env.HOME)
  fs.mkdirSync(env.PATH)
  fs.copyFileSync(process.execPath, path.join(env.PATH, 'node'))
  const browser = await chromium.launch({ executablePath: process.env.CHROME })
  const edit = 'Confirm the print deadline ' + randomUUID()
  try {
    for (const cmd of ['open', 'reopen']) {
      const page = await browser.newPage()
      const url = new URL(launch(cmd))
      assert.equal(url.hostname, '127.0.0.1')
      // WM-9 "Show the editor came from this archive."
      const client = page.waitForResponse(new URL('/chrome-client.js', url).href)
      await page.goto(url.href)
      const bytes = await (await client).body()
      assert.equal(digest(bytes), report.files['chrome-client.js'].sha256)
      const frame = page.frameLocator('#artifact')
      const editor = frame.locator('.ProseMirror')
      await editor.waitFor()
      if (cmd === 'open') {
        assert.match(await editor.innerText(), /poster A/)
        await frame.getByRole('button', { name: 'Markdown', exact: true }).click()
        const source = frame.getByLabel('Markdown source')
        await source.fill((await source.inputValue()) + '\n\n' + edit)
        await frame.getByRole('button', { name: 'Save draft', exact: true }).click()
        await frame.locator('.brief-actions').getByText('Draft v2').waitFor()
        assert.ok(JSON.parse(read('session/state.json')).brief.includes(edit))
      } else {
        await editor.getByText(edit, { exact: true }).click({ trial: true })
        if (process.argv[3]) await page.screenshot({ path: process.argv[3] })
      }
      await page.close()
      launch('close')
      assert.equal(JSON.parse(read('session/state.json')).ended, true)
      console.log(cmd, 'served', digest(bytes), 'and closed with', edit)
    }
  } finally {
    await browser.close()
    if (fs.existsSync(path.join(root, 'session/state.json')) && !JSON.parse(read('session/state.json')).ended) launch('close')
  }
} finally {
  fs.rmSync(temp, { recursive: true, force: true })
}
