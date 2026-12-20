import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { chromium } from 'playwright'

const previous = process.argv[2]
const current = path.resolve(import.meta.dirname, '../../skills/workshop/scripts/workshop.mjs')
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-rename-'))
const dir = temp + '/review'
const run = (launcher, command, ...args) =>
  JSON.parse(execFileSync(process.execPath, [launcher, command, dir, ...args], { encoding: 'utf8' }))
const input = temp + '/design.json'
const edit = temp + '/edit.json'
const title = 'Alignment Workshop notes'
const brief = 'Compare Alignment Workshop with PStack Workshop.'
const { design } = JSON.parse(fs.readFileSync(path.join(path.dirname(current), 'workshop/example.json')))
fs.writeFileSync(input, JSON.stringify({ brief, design: { ...design, title } }))
const browser = await chromium.launch({ executablePath: process.env.CHROME })
let launcher = previous
try {
  // WT-3 "Test reopening a pre-rename session with drafts intact."
  const first = run(previous, 'open', input)
  const page = await browser.newPage()
  page.setDefaultTimeout(8000)
  await page.goto(first.url)
  assert.equal(await page.title(), 'Alignment Workshop')
  const proposed = title + ' for Monday'
  fs.writeFileSync(edit, JSON.stringify({ key: first.key, changes: [['/title', proposed]], reply: 'Review this.' }))
  const draft = run(previous, 'revise', edit)
  assert.equal(draft.proposal, true)
  run(previous, 'close')
  launcher = current
  const resumed = run(current, 'reopen')
  assert.equal(resumed.key, draft.key)
  assert.equal(resumed.proposal, true)
  assert.equal(JSON.parse(fs.readFileSync(resumed.design)).title, proposed)

  const { cache } = JSON.parse(execFileSync(process.execPath, [current, 'readiness']))
  const { fetchJson, postAgentReply, createPollOutput } = await import(cache + '/editor/dist/client.mjs')
  const unavailable = 'http://127.0.0.1:1'
  await assert.rejects(fetchJson(unavailable), /PStack Workshop server connection failed/)
  await assert.rejects(postAgentReply(unavailable, brief, input), /PStack Workshop server connection failed/)
  await assert.rejects(fetchJson('data:text/plain,broken'), /PStack Workshop poll response was interrupted/)
  const file = 'Lavish Editor notes.html'
  const ended = createPollOutput({ file, response: { status: 'ended' } })
  assert.match(ended.next_step, /PStack Workshop session for Lavish Editor notes\.html has ended/)
  const disconnected = createPollOutput({ file, response: { status: 'browser_disconnected' } })
  assert.match(disconnected.next_step, /PStack Workshop review window/)

  await page.route('**/chrome-client.js', route => route.abort())
  await page.route('**/health', route => route.fulfill({ status: 503 }))
  await page.goto(resumed.url)
  assert.equal(await page.locator('#layoutGateTitle').innerText(), 'PStack Workshop could not finish loading.')
  assert.match(await page.locator('#layoutGateCopy').innerText(), /^The PStack Workshop editor script did not load\./)
  await page.getByRole('button', { name: 'Check and reload' }).click()
  await page.getByText('PStack Workshop is still not running.', { exact: false }).waitFor()
  await page.unroute('**/health')
  await page.route('**/health', () => {})
  await page.getByRole('button', { name: 'Check and reload' }).click()
  await page.getByText('PStack Workshop did not answer the check', { exact: false }).waitFor()
  await page.unrouteAll()

  // WT-1 "Replace “Alignment Workshop” with “PStack Workshop” in the editor header, page titles, prompts and newly exported pages."
  await page.goto(resumed.url)
  assert.equal(await page.title(), 'PStack Workshop')
  assert.equal(await page.locator('.brand-mark').innerText(), 'PStack Workshop')
  // WT-5 "Keep `/workshop`, the `alignment-workshop` model role, existing session files, `LAVISH_AXI_*`, `window.lavish` and message names compatible."
  const canvas = page.frameLocator('#artifact')
  await canvas.getByRole('heading', { name: proposed, exact: true }).first().waitFor()
  const updated = proposed + ' at noon'
  fs.writeFileSync(edit, JSON.stringify({ key: resumed.key, changes: [['/title', updated]], reply: 'Updated.' }))
  const revised = run(current, 'revise', edit)
  assert.equal(JSON.parse(fs.readFileSync(revised.design)).title, updated)
  // WT-2 "Preserve user-authored titles and text."
  const bundle = temp + '/export'
  await canvas.getByRole('heading', { name: updated, exact: true }).first().waitFor()
  await canvas.getByRole('button', { name: 'Review proposal' }).first().click()
  await canvas.getByRole('button', { name: 'Queue keep proposal' }).click()
  await page.locator('#send').click()
  const kept = run(current, 'next', '12')
  assert.equal(kept.proposal, false)
  run(current, 'export', bundle)
  const exported = JSON.parse(fs.readFileSync(bundle + '/design.json'))
  assert.equal(exported.design.title, updated)
  assert.equal(exported.brief, brief)
  assert.match(fs.readFileSync(bundle + '/walkthrough.html', 'utf8'), /<title>PStack Workshop walkthrough<\/title>/)
  console.log('PStack Workshop reopened and edited an Alignment Workshop draft and preserved the exported text.')
} finally {
  await browser.close()
  if (fs.existsSync(dir + '/state.json')) run(launcher, 'close')
  fs.rmSync(temp, { recursive: true, force: true })
}
