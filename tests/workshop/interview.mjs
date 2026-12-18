import fs from 'node:fs'
import { execFileSync, execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import path from 'node:path'
import os from 'node:os'

const launcher = path.resolve(import.meta.dirname, '../../skills/workshop/scripts/workshop.mjs')
const run = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-grill-'))
const call = (cmd, ...args) =>
  JSON.parse(execFileSync(process.execPath, [launcher, cmd, run, ...args], { encoding: 'utf8' }))
const next = async () =>
  JSON.parse((await promisify(execFile)(process.execPath, [launcher, 'next', run, '12'])).stdout)
const seed = JSON.parse(fs.readFileSync(import.meta.dirname + '/waitlist.json'))
seed.design.questions[0].reference = { label: 'Offer screen', revision: 'v3', url: 'https://example.org/offer' }
const input = run + '.json'
fs.writeFileSync(input, JSON.stringify(seed))
const info = call('open', input)
fs.unlinkSync(input)
const browser = await chromium.launch({ executablePath: process.env.CHROME })
try {
  const p = await browser.newPage({ viewport: { width: 1420, height: 920 } })
  p.setDefaultTimeout(6500)
  const errors = []
  p.on('pageerror', (e) => errors.push(e.message))
  const f = p.frameLocator('#artifact')
  const click = (name) => f.getByRole('button', { name, exact: true }).first().click()
  const choices = f.locator('.outcomes')
  const selected = () => choices.locator('button[aria-pressed=true]').count()
  await p.goto(info.url)
  await f.locator('#Q1').waitFor()
  const ref = f.locator('.decision-reference')
  assert.match(await ref.innerText(), /Offer screen · v3/)
  assert.equal(await ref.getByRole('link').getAttribute('href'), 'https://example.org/offer')
  await ref.locator('summary').click()
  await ref.getByLabel('Reference PNG').setInputFiles({
    name: 'offer.png',
    mimeType: 'image/png',
    buffer: Buffer.from(
      'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR7kAAAAASUVORK5CYII=',
      'base64',
    ),
  })
  await ref.locator('img').waitFor()
  assert.equal(await ref.locator('img').evaluate((img) => img.naturalWidth), 1)
  assert.doesNotMatch(fs.readFileSync(info.spec, 'utf8'), /offer\.png|blob:|data:image/)
  await ref.getByRole('button', { name: 'Remove preview' }).click()
  assert.equal(await ref.locator('img').count(), 0)
  await ref.locator('summary').click()
  assert.equal(await selected(), 0)
  assert.equal(await f.locator('#Q2').count(), 0)
  assert.match(fs.readFileSync(info.spec, 'utf8'), /Proposed · Open to everyone/)
  assert.equal(await f.getByRole('button', { name: 'Continue' }).isDisabled(), true)
  assert.equal(await f.locator('.stakes').isVisible(), true)
  assert.equal(await choices.locator('svg').count(), 2)
  assert.equal(await f.getByText('Replay saved scenario').count(), 0)
  await click('Open to everyone')
  await click('Review answers →')
  assert.equal(await f.locator('.recap').count(), 1)
  await click('Change')
  await click('Keep waitlist priority')
  await click('Next question →')
  assert.match(await choices.innerText(), /Bo can book at 5:07/)
  assert.equal(await selected(), 0)
  await f.getByRole('button', { name: /Find a match/ }).click()
  await f.locator('.tie').waitFor()
  assert.equal(await choices.isVisible(), true)
  assert.equal(await f.locator('input[type=range]').first().inputValue(), '0')
  await f.getByRole('button', { name: /Find a difference/ }).click()
  assert.equal(await f.locator('input[type=range]').first().inputValue(), '-1')
  await click('Cap her offer at 5:05')
  const pendingPair = next()
  await p.locator('#chatInput').fill('Explain the timing.')
  await p.locator('#chatInput').press('Enter')
  const question = await pendingPair
  await click('Review answers →')
  assert.equal(await f.locator('.recap').count(), 2)
  await f.getByLabel(/Save both 4:59 and 5:00/).check()
  await click('Send answers')
  fs.writeFileSync(
    run + '/clarify.json',
    JSON.stringify({
      key: question.key,
      reply: 'Review the clock.',
      changes: [['/questions/0/why', 'A queue preserves priority.']],
    }),
  )
  call('reply', run + '/clarify.json')
  await f
    .getByText(/Update 1 · Review feedback/)
    .first()
    .waitFor()
  const listener = next()
  const proposal = await listener
  assert.ok(proposal.proposal && !proposal.pending, proposal.reply)
  const spec = fs.readFileSync(run + '/proposal.md', 'utf8')
  assert.match(spec, /Picked for review · Cap her offer/)
  assert.equal(spec.match(/Matches · Q2/g).length, 2)
  await click('← Back')
  await f
    .getByText(/Matches · Q2/)
    .first()
    .waitFor()
  await click('Honor the original deadline')
  await f
    .getByText(/Changed · Q2/)
    .first()
    .waitFor()
  const pending = next()
  await p.locator('#chatInput').fill('Could we adjust the cutoff?')
  await p.locator('#chatInput').press('Enter')
  const msg = await pending
  assert.equal(JSON.parse(msg.pending[0].focus).question, 'Q2')
  await click('← Back')
  await click('Open to everyone')
  await click('Review proposal')
  await click('Queue answers')
  await click('Review proposal')
  fs.writeFileSync(
    run + '/reply.json',
    JSON.stringify({
      key: msg.key,
      reply: 'Review the timing.',
      changes: [['/questions/1/why', 'Compare a shorter window.']],
    }),
  )
  call('reply', run + '/reply.json')
  await f.getByText(/Reply to Q2 · inactive/).waitFor()
  assert.equal(await f.locator('#Q2').count(), 0)
  assert.equal(
    await choices.locator('button[aria-pressed=true]').getAttribute('aria-label'),
    'Open to everyone',
  )
  const late = next()
  await p.locator('#send').click()
  const rebased = await late
  assert.doesNotMatch(rebased.reply, /Outdated/)
  assert.equal(JSON.parse(fs.readFileSync(rebased.design)).questions[0].answer, 0)
  await f
    .getByText(/Update 4 · Review feedback/)
    .first()
    .waitFor()
  await p.setViewportSize({ width: 390, height: 830 })
  await click('Keep waitlist priority')
  await click('Next question →')
  await f.locator('#Q2').waitFor()
  assert.equal(await f.locator('body').evaluate((b) => b.scrollWidth <= b.clientWidth), true)
  const suggestion = next()
  await click('Other')
  assert.equal(await f.getByRole('button', { name: 'Continue' }).isDisabled(), true)
  await f.getByLabel('Your own answer').fill('Let Bo book only after Ana declines.')
  await click('Review answers →')
  await click('Send answers')
  const idea = await suggestion
  assert.equal(idea.pending, undefined)
  assert.equal(idea.followUp.kind, 'manual')
  const custom = JSON.parse(fs.readFileSync(idea.design)).questions[1]
  assert.equal(custom.other, 'Let Bo book only after Ana declines.')
  assert.equal(custom.answer, -1)
  assert.equal(custom.picked, true)
  await f
    .getByText(/Update 5 · Review feedback/)
    .first()
    .waitFor()
  await click('All tools +')
  await click('Replay saved scenario')
  await f.locator('#Replay').waitFor()
  await click('Decisions')
  await f.locator('#Q2').waitFor()
  assert.deepEqual(errors, [])
  const fixture = path.resolve(import.meta.dirname, '../../skills/workshop')
  const input = JSON.parse(fs.readFileSync(fixture + '/scripts/workshop/example.json'))
  const format = fs.readFileSync(fixture + '/references/workshop-design.md', 'utf8')
  const experiment = JSON.parse(format.split('```json')[1].split('```')[0])
  input.design.focus = 'Interview'
  input.design.experiments = [experiment]
  input.design.questions[0].compare = experiment.id
  const temp = run + '/retry.json'
  fs.writeFileSync(temp, JSON.stringify(input))
  const retry = run + '/retry'
  const session = JSON.parse(execFileSync(process.execPath, [launcher, 'open', retry, temp]))
  try {
    await p.goto(session.url)
    await f.locator('.tie').waitFor()
    await click('Retry')
    await choices.getByText('Possible duplicate').waitFor()
    assert.equal(await f.locator('.tie').count(), 0)
  } finally {
    execFileSync(process.execPath, [launcher, 'close', retry])
  }

  console.log(
    'Visual interview, shared inputs, boundary, pinned outcome, late reply, conditional answers and narrow layout passed.',
  )
} finally {
  await browser.close()
  if (!fs.existsSync(run + '/session.lock') && !call('status').pending) {
    call('close')
    fs.rmSync(run, { recursive: true, force: true })
  } else console.error('Interrupted interview at ' + run)
}
