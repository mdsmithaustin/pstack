import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { chromium } from 'playwright'

const cli = path.resolve(import.meta.dirname, '../../skills/workshop/scripts/workshop.mjs')
const call = (...args) => execFileSync(process.execPath, [cli, ...args], { encoding: 'utf8', stdio: 'pipe' })
const run = (...args) => JSON.parse(call(...args))
const root = call('prepare').trim()
const { attach } = await import(root + '/snapshots.mjs')
const { check, apply } = await import(root + '/patches.mjs')
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-captures-'))
const dir = temp + '/workshop'
const bundle = temp + '/bundle'
const seed = JSON.parse(fs.readFileSync(import.meta.dirname + '/waitlist.json'))
const write = (name, value) => {
  const file = temp + '/' + name + '.json'
  fs.writeFileSync(file, JSON.stringify(value))
  return file
}
const read = (file) => JSON.parse(fs.readFileSync(file))
const browser = await chromium.launch({ executablePath: process.env.CHROME })
const first = 'https://www.figma.com/design/ABC/Offer?node-id=1-5'
const second = 'https://www.figma.com/design/ABC/branch/XYZ/Offer?node-id=1-5'
const observedAt = '2026-10-14T00:00:00Z'
const a = { url: first.replace('1-5', '1%3A5'), revision: 'r1', observedAt, facts: ['No click'], png: 'a.png' }
const b = { url: 'https://figma.com/file/XYZ/OldTitle?node-id=1-5', revision: 'r3', observedAt, png: 'b.png' }
for (const [i, url] of [first, second].entries())
  seed.design.questions[i].reference = { label: 'Offer ' + i, revision: 'initial', url: url + '&t=temporary' }
a.evidence = { frame: { id: '1:5', name: 'Offer' }, interactions: ['hover'] }
seed.captures = [b, a]
try {
  const page = await browser.newPage()
  page.setDefaultTimeout(8000)
  for (const [i, name] of ['a', 'b', 'c'].entries()) {
    await page.setViewportSize({ width: 80 + i, height: 72 })
    await page.screenshot({ path: temp + '/' + name + '.png' })
  }
  await page.setViewportSize({ width: 1360, height: 960 })
  fs.symlinkSync(temp + '/a.png', temp + '/link.png')
  fs.writeFileSync(temp + '/bad.png', 'bad')
  const model = check(seed.design)
  for (const captures of [
    [{ ...a, evidence: { frame: { id: '1:6' } } }],
    [a, a], [{ ...a, png: '../a.png' }], [{ ...a, png: 'link.png' }], [{ ...a, png: 'bad.png' }],
    [a, { ...b, url: first + '&node-id=1-6' }], [{ ...a, sha256: '0'.repeat(64) }],
    [{ ...a, url: first.replace('figma.com', 'figma.com.example.org') }],
    [{ ...b, url: first.replace('1-5', '1-7') }],
  ]) assert.throws(() => attach(model, captures, temp, temp))
  const shared = structuredClone(model)
  shared.questions[1].reference.url = first
  assert.deepEqual(attach(shared, [a], temp, temp).changes, ['Q1', 'Q2'])
  const session = run('open', dir, write('seed', seed))
  const current = read(session.design)
  const [q1, q2] = current.questions
  const hash = q1.reference.snapshot.sha256
  assert.notEqual(hash, q2.reference.snapshot.sha256)
  assert.equal(q1.reference.url, first)
  assert.equal(q2.reference.url, second)
  assert.throws(() => apply(current, [['/questions/0/reference/url', second]]), /refresh/)
  for (const q of current.questions) q.picked = true
  for (const change of [{ evidence: { ...a.evidence, interactions: ['click'] } }, { png: 'c.png' }, { revision: 'r2' }, { facts: ['Opens confirmation'] }]) {
    const result = attach(current, [{ ...a, ...change }], temp, temp)
    assert.deepEqual(result.changes, ['Q1'])
    assert.equal(result.design.questions[0].picked, undefined)
    assert.equal(result.design.questions[1].picked, true)
    assert.deepEqual(result.design.cases, model.cases)
  }
  const refresh = (captures, key = session.key) => run('refresh', dir, write('update', { key, captures }))
  assert.throws(() => refresh([a], 'old'), /Stale revision/)
  assert.equal(refresh([{ ...a, observedAt: '2026-10-15T00:00:00Z' }]).key, session.key)
  // Simulate a connected workshop without contacting Figma.
  const state = read(dir + '/state.json')
  state.figma = { Q1: first }
  state.checked = observedAt
  fs.writeFileSync(dir + '/state.json', JSON.stringify(state))
  const update = refresh([{ ...a, revision: 'Figma MCP', png: 'c.png' }])
  assert.ok(update.proposal)
  assert.deepEqual(update.changes, ['Q1'])
  assert.equal(read(update.design).questions[0].reference.snapshot.previous.sha256, hash)
  assert.throws(() => run('export', dir, bundle), /Resolve pending/)
  assert.ok(fs.readFileSync(session.spec, 'utf8').includes('references/' + hash + '.png'))
  const frame = page.frameLocator('#artifact')
  const button = (name) => frame.getByRole('button', { name, exact: true }).first()
  const image = frame.locator('.frame-evidence img')
  async function width() {
    await image.waitFor()
    return image.evaluate(async (img) => { await img.decode(); return img.naturalWidth })
  }
  await page.goto(session.url)
  assert.equal(await width(), 82)
  const links = frame.locator('.frame-diff a')
  assert.equal(await links.first().getAttribute('href'), 'references/' + hash + '.png')
  assert.equal(await links.last().getAttribute('href'), first)
  assert.equal(await links.last().getAttribute('target'), '_blank')
  assert.match(await links.last().innerText(), /Open latest in Figma/)
  assert.match(await frame.locator('.decision-reference').innerText(), /Offer 0 · Figma /)
  assert.doesNotMatch(await frame.locator('.decision-reference').innerText(), /Figma MCP/)
  const latest = read(update.design).questions[0].reference.snapshot.sha256
  assert.equal(await frame.getByText('View saved image ↗').getAttribute('href'), 'references/' + latest + '.png')
  await button('Review proposal').click()
  await button('Queue discard').click()
  await page.locator('#send').click()
  const discarded = run('next', dir, '8')
  assert.equal(discarded.proposal, false)
  assert.equal(read(discarded.design).questions[0].reference.snapshot.sha256, hash)
  assert.equal(fs.readdirSync(dir + '/site/references').length, 2)
  assert.equal(fs.readdirSync(dir + '/references').length, 4)
  run('export', dir, bundle)
  assert.deepEqual(fs.readdirSync(bundle).sort(), ['brief.md', 'design.json', 'handoff.md', 'references'])
  assert.equal(fs.readdirSync(bundle + '/references').length, 3)
  const dataFile = bundle + '/references/' + q1.reference.snapshot.evidence + '.json'
  assert.deepEqual(read(dataFile), a.evidence)
  assert.ok(!fs.readFileSync(bundle + '/design.json', 'utf8').includes(session.key))
  const offline = run('open', temp + '/offline', bundle + '/design.json')
  await page.goto(offline.url)
  await page.reload()
  assert.equal(await width(), 80)
  await button('Keep waitlist priority').click()
  await button('Next question →').click()
  await frame.locator('#Q2').waitFor()
  assert.equal(await width(), 81)
  const original = fs.readFileSync(dataFile)
  fs.writeFileSync(dataFile, '{}')
  assert.throws(() => run('open', temp + '/altered', bundle + '/design.json'), /Evidence digest mismatch/)
  fs.writeFileSync(dataFile, original)
  fs.copyFileSync(temp + '/b.png', bundle + '/references/' + hash + '.png')
  assert.throws(() => run('open', temp + '/corrupt', bundle + '/design.json'), /digest mismatch/)
  console.log('Snapshot binding, refresh, discard, export, browser reload and tamper checks passed.')
} finally {
  await browser.close()
  for (const folder of [dir, temp + '/offline']) if (fs.existsSync(folder + '/state.json')) run('close', folder)
  fs.rmSync(temp, { recursive: true, force: true })
}
