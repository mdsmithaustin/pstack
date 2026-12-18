import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { execFileSync, execFile } from 'node:child_process'
import { promisify } from 'node:util'
import assert from 'node:assert/strict'
import { chromium } from 'playwright'

const launcher = path.resolve(import.meta.dirname, '../../skills/workshop/scripts/workshop.mjs')
const build = execFileSync(process.execPath, [launcher, 'prepare'], { encoding: 'utf8' }).trim()
const { active, answers, replay, markdown } = await import(build + '/model.mjs')
const { pollCommand, stale, challenge, tally } = await import(build + '/polls.mjs')
const { interviewInput, continueInterview } = await import(build + '/grilling.mjs')
const { check, localChange } = await import(build + '/patches.mjs')
const input = JSON.parse(fs.readFileSync(import.meta.dirname + '/waitlist.json'))
const m = check(input.design)
input.reviewers = ['Rae', 'Eve', 'Sam']
const custom = structuredClone(m)
const text = 'An earlier decline needs an undo window. How long?'
const answer = localChange(custom, 'Q1: Other — ' + text)
assert.equal(answer.other, text)
Object.assign(custom.questions[0], { picked: true, answer: -1, other: text })
assert.deepEqual(answers(custom), { Q1: -1, Q2: -1 })
assert.equal(active(custom).edges.length, 0)
assert.equal(active(custom).qs.length, 1)
assert.equal(replay(custom, custom.cases[0].steps)[0].unresolved, true)
assert.equal(interviewInput(custom).comparisons.length, 0)
assert.match(markdown(custom, 'test', input.brief), /Other · An earlier/)
const ask = {
  resolves: 'Q1',
  dependsOn: [],
  situation: 'Ana taps decline at 5:02.',
  prompt: 'How long for undo?',
  why: 'One minute delays Bo briefly.',
  actor: 'Ana',
  action: 'Undo at 5:04',
  from: m.start,
  options: [
    { label: 'One minute', to: 'Bo', event: 'Too late' },
    { label: 'Three minutes', to: 'Ana', event: 'Restored' },
  ],
}
const clarified = continueInterview(custom, { kind: 'ask', questions: [ask] }).model
assert.equal(active(clarified).qs.at(-1).id, 'Q3')
clarified.questions[0].other = 'Another idea'
assert.equal(active(clarified).qs.length, 1)
const both = continueInterview(custom, { kind: 'ask', questions: [{ ...ask, dependsOn: ['Q1'] }] })
assert.deepEqual(both.model.questions.at(-1), continueInterview(custom, { kind: 'ask', questions: [ask] }).model.questions.at(-1))
assert.throws(() => continueInterview(custom, { kind: 'ask', questions: [{ ...ask, dependsOn: ['Q2'] }] }))
const state = { reviewers: input.reviewers, n: 1 }
pollCommand(state, m, { action: 'start', question: 'Q1', inputs: {}, example: m.cases[0].title })
const poll = state.polls[0]
const send = (response) => pollCommand(state, m, { action: 'reply', poll: poll.id, response })
const abstain = { basis: poll.basis, slot: poll.slots[0].slot, vote: 'abstain', reason: '' }
assert.throws(() => send({ ...abstain, basis: 'a'.repeat(64) }))
assert.throws(() => send({ ...abstain, vote: 0 }))
send(abstain)
assert.throws(() => send(abstain))
assert.equal(challenge(poll, m), false)
assert.deepEqual(
  tally(poll).map((r) => r.answer),
  ['Abstain', 'No reply', 'No reply'],
)
const changed = structuredClone(m)
changed.questions[1].why = 'Unrelated clarification'
assert.equal(stale(poll, changed), false)
changed.questions[0].reference = { revision: 'v2', label: 'New frame' }
assert.equal(stale(poll, changed), true)
const prior = structuredClone(m)
prior.questions[0].answer = 1
const waitlist = { reviewers: input.reviewers, n: 1 }
const exp = prior.experiments.find((exp) => exp.id === prior.questions[1].compare)
const { defaults } = await import(build + '/experiment.mjs')
pollCommand(waitlist, prior, {
  action: 'start',
  question: 'Q2',
  example: prior.cases[0].title,
  inputs: defaults(exp),
})
prior.questions[0].answer = 0
assert.equal(stale(waitlist.polls[0], prior), true)
assert.throws(() => send({ ...abstain, slot: poll.slots[1].slot, vote: 'other', reason: 'No other text' }))
assert.throws(() => pollCommand({ reviewers: [] }, m, { action: 'start', question: 'Q1' }))
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-poll-'))
const dir = tmp + '/run'
fs.writeFileSync(tmp + '/input.json', JSON.stringify(input))
const call = (cmd, ...args) => JSON.parse(execFileSync(process.execPath, [launcher, cmd, dir, ...args]))
const next = async () =>
  JSON.parse((await promisify(execFile)(process.execPath, [launcher, 'next', dir, '10'])).stdout)
const browser = await chromium.launch({ executablePath: process.env.CHROME })
try {
  const info = call('open', tmp + '/input.json')
  const page = await browser.newPage({ viewport: { width: 1190, height: 890 } })
  page.setDefaultTimeout(7800)
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  await page.goto(info.url)
  const f = page.frameLocator('#artifact')
  const click = (name) => f.getByRole('button', { name, exact: true }).first().click()
  const action = async (name) => {
    const request = next()
    await click(name)
    const result = await request
    assert.ok(!result.pending)
    assert.equal(info.key, result.key)
    return result
  }
  await click('Poll reviewers')
  await action('Start poll')
  await f.getByText('Download ballot 1').waitFor()
  for (let i = 1; i <= 2; i++) {
    const wait = page.waitForEvent('download')
    await click('Download ballot ' + i)
    const file = tmp + '/ballot' + i + '.html'
    await (await wait).saveAs(file)
    const html = fs.readFileSync(file, 'utf8')
    assert.ok(
      !html.includes(info.key) && !html.includes(input.reviewers[i % 2]) && !html.includes('Suggested'),
    )
    const view = await browser.newPage()
    view.setDefaultTimeout(4000)
    await view.goto(pathToFileURL(file).href)
    await view.getByText(i === 1 ? 'Open to everyone' : 'Other', { exact: true }).click()
    if (i === 2) await view.getByLabel('Your own answer').fill('Hold for the first two people.')
    await view.getByLabel('Reason', { exact: true }).fill(i === 1 ? 'Fill the wheel.' : 'Respect the queue.')
    await view.getByText('Prepare response').click()
    if (i === 1) {
      const download = view.waitForEvent('download')
      await view.getByText('Download response').click()
      await (await download).saveAs(tmp + '/reply.json')
      await f.locator('#reviewers input[type=file]').setInputFiles(tmp + '/reply.json')
    } else
      await f
        .getByLabel('Response text')
        .fill(await view.getByLabel('Response', { exact: true }).inputValue())
    await view.close()
    await action('Record response')
    await f.getByText(i === 1 ? 'Fill the wheel.' : 'Respect the queue.').waitFor()
  }
  await action('Close poll')
  await f.getByText('No reply', { exact: true }).waitFor()
  const closed = JSON.parse(fs.readFileSync(dir + '/state.json'))
  assert.equal(challenge(closed.polls[0], closed.base), true)
  assert.equal(closed.draft, null)
  assert.equal(closed.base.questions[0].picked, undefined)
  assert.equal(closed.context.acceptedRevision, undefined)
  assert.deepEqual(errors, [])
  console.log(
    'Custom answers, inactive branches, independent ballots, duplicate and stale replies, dissent and abstention passed.',
  )
} finally {
  await browser.close()
  if (fs.existsSync(dir + '/state.json')) call('close')
  fs.rmSync(tmp, { recursive: true, force: true })
}
