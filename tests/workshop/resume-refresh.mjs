import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { chromium } from 'playwright'

const scripts = path.resolve(import.meta.dirname, '../../skills/workshop/scripts')
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-refresh-'))
const run = (cmd, ...args) => JSON.parse(execFileSync(process.execPath, [scripts + '/workshop.mjs', cmd, dir, ...args]))
const first = run('open', scripts + '/workshop/example.json')
try {
  const browser = await chromium.launch({ executablePath: process.env.CHROME })
  try {
    const page = await browser.newPage()
    page.setDefaultTimeout(6500)
    await page.goto(first.url)
    const graph = page.frameLocator('#artifact').locator('.graph svg')
    await graph.getByText('Retry').first().waitFor()
    const chat = page.locator('#chatInput')
    await chat.fill('Unsent draft')
    // R-3 "The browser sometimes displays stale content."
    for (const action of ['Resend', 'Retry', 'Resend']) {
      const { key, url } = run('open')
      assert.equal(url, first.url)
      const changes = ['/edges/0/action', '/edges/1/action', '/cases/0/steps/0/action'].map(p => [p, action])
      fs.writeFileSync(dir + '/edit.json', JSON.stringify({ key, changes, reply: 'Rename to ' + action }))
      assert.equal(run('revise', dir + '/edit.json').proposal, true)
      await graph.getByText(action).first().waitFor()
      assert.equal(await chat.inputValue(), 'Unsent draft')
      console.log('Live graph shows', action, 'and kept the unsent draft.')
    }
  } finally {
    await browser.close()
  }
} finally {
  run('close')
  fs.rmSync(dir, { recursive: true, force: true })
}
