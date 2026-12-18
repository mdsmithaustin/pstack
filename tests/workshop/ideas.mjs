import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import { execFileSync } from 'node:child_process'
import { chromium } from 'playwright'

const tool = path.resolve(import.meta.dirname, '../../skills/workshop/scripts/workshop.mjs')
const root = execFileSync(process.execPath, [tool, 'prepare'], { encoding: 'utf8' }).trim()
const { check, apply, localChange } = await import(root + '/patches.mjs')
const { designSpace, compareFork, currentEntry, logIdea, matches, trialStatus } = await import(
  root + '/ideas.mjs'
)
const input = import.meta.dirname + '/waitlist.json'
const model = check(JSON.parse(fs.readFileSync(input)).design)
const [q1, q2] = model.questions
assert.ok(localChange(model, 'What did I choose for Q2?').defer)
assert.equal(localChange(model, 'What did I choose for Q1? And why?'), undefined)
assert.match(localChange(model, 'What did I choose for Q1?').reply, /No answer saved/)
Object.assign(q1, { answer: 1, picked: true })
const frozen = structuredClone(model)
const space = designSpace(model, q2)
assert.equal(space.samples.length, 4)
assert.deepEqual(matches(space.samples, [0, 1, 0, 0]), [])
assert.deepEqual(matches(space.samples, [0, 0, 0, 0]), [0])
assert.ok(compareFork(model, space.models[1]).changes.length)
assert.equal(compareFork(model, designSpace(model, q1).models[0]).hidden[0].id, 'Q2')
const record = { kind: 'trial', who: 'Desk', signal: 'Confusion', size: 2, threshold: 1, observations: [] }
const start = logIdea(model, { question: 'Q2', record })
assert.throws(() => apply(start, [['/notebook/0/record/threshold', 2]]))
assert.throws(() => logIdea(model, { question: 'Q2', record: { ...record, threshold: 3 } }))
assert.throws(() => logIdea(start, { question: 'Q1', index: 0, observation: { seen: true, detail: 'note' } }))
const observe = (m) => logIdea(m, { question: 'Q2', index: 0, observation: { seen: true, detail: 'note' } })
const one = observe(start)
assert.equal(trialStatus(one.notebook[0].record).review, true)
assert.throws(() => observe(observe(one)))
const changed = structuredClone(one)
changed.questions[0].answer = 0
assert.ok(!currentEntry(changed, one.notebook[0]))
assert.throws(() => observe(changed))
assert.deepEqual(model, frozen)
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'ws-ideas-'))
const dir = tmp + '/study'
const call = (cmd, ...args) =>
  JSON.parse(
    execFileSync(process.execPath, [tool, cmd, dir, ...args], {
      env: { ...process.env, PATH: tmp + path.delimiter + process.env.PATH },
    }),
  )
fs.writeFileSync(tmp + '/codex', '#!/bin/sh\ntouch "' + tmp + '/called"\nexit 1\n', { mode: 0o700 })
const browser = await chromium.launch({ executablePath: process.env.CHROME })
try {
  const { url } = call('open', input, '--harness', 'codex')
  const p = await browser.newPage({ viewport: { width: 1250, height: 840 } })
  p.setDefaultTimeout(10000)
  const errors = []
  p.on('pageerror', (e) => errors.push(e.message))
  await p.goto(url)
  const f = p.frameLocator('#artifact')
  const lab = f.locator('#idea-lab')
  const click = (name) => f.getByRole('button', { name, exact: true }).first().click()
  const chat = async (msg) => {
    await p.locator('#chatInput').fill(msg)
    await p.locator('#chatInput').press('Enter')
  }
  const read = () => JSON.parse(fs.readFileSync(dir + '/current.json'))
  await f.locator('#Q1').waitFor()
  await chat('Q1: B')
  await f.locator('#Q1').waitFor()
  await click('Next question →')
  await f.locator('#Q2').waitFor()
  await chat('What did I choose for Q1?')
  await p.locator('.bubble.agent').filter({ hasText: 'You chose “Keep waitlist priority”' }).waitFor()
  await click('Idea lab')
  await lab.getByText('Build a third option').waitFor()
  await click('4:48 · Bo can book at 5:07.')
  await lab.getByText('New combination').waitFor()
  await click('Save mix')
  await lab.getByText('Experiment notebook · 1').waitFor()
  assert.equal(read().notebook[0].record.kind, 'remix')
  await click('Through their eyes')
  await lab.locator('.cast button').last().click()
  await lab.locator('li.spot').first().waitFor()
  await click('Flip a choice')
  await lab.locator('.switch').first().waitFor()
  await click('Blind test')
  assert.equal(await lab.locator('.reveal').count(), 0)
  await lab.getByLabel('What will happen?').fill('Bo gets a turn')
  await click('Reveal outcome')
  await lab.locator('.reveal').waitFor()
  await click('Save comparison')
  await lab.getByText('Experiment notebook · 2').waitFor()
  await click('Field test')
  await lab.getByLabel('Who or what will you observe?').fill('Front desk')
  await lab.getByLabel(/Which visible signal/).fill('Second call')
  await click('Start field test')
  await lab.locator('.observations').waitFor()
  for (const [i, detail] of ['Asked again', 'Called twice'].entries()) {
    await lab.getByLabel('What happened?').fill(detail)
    await click('Observed')
    await lab.getByText(new RegExp(i + 1 + ' of 5 recorded')).waitFor()
  }
  await lab.getByText(/Threshold reached/).waitFor()
  assert.equal(read().questions[1].picked, undefined)
  assert.equal(read().questions[0].answer, 1)
  assert.match(fs.readFileSync(dir + '/proposal.md', 'utf8'), /Revisit this decision/)
  await p.reload()
  await f.locator('#Q2').waitFor()
  await click('Idea lab')
  await click('Field test')
  await lab.getByText(/Threshold reached/).waitFor()
  await click('Mix outcomes')
  await lab.getByLabel('Invent a situation').fill('The email bounced')
  await lab.getByRole('combobox', { name: 'Proposed result' }).selectOption({ index: 1 })
  await click('Draft as Other →')
  await f.locator('#Q2').waitFor()
  assert.match(await f.locator('.other textarea').inputValue(), /The email bounced/)
  assert.equal(read().questions[1].picked, undefined)
  assert.ok(!fs.existsSync(tmp + '/called'))
  assert.deepEqual(errors, [])
  console.log('Idea lab, replay, predictions, evidence, local drafting and fast lookups passed.')
} finally {
  await browser.close()
  if (fs.existsSync(dir + '/state.json')) call('close')
  fs.rmSync(tmp, { recursive: true, force: true })
}
