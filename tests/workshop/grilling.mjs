import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { promisify } from 'node:util'
import { execFile, execFileSync } from 'node:child_process'
import assert from 'node:assert/strict'
import { chromium } from 'playwright'

const skill = path.resolve(import.meta.dirname, '../../skills/workshop')
const launcher = skill + '/scripts/workshop.mjs'
const build = execFileSync(process.execPath, [launcher, 'prepare'], { encoding: 'utf8' }).trim()
const { beginReview, continueInterview } = await import(build + '/grilling.mjs')
const { pinExample } = await import(build + '/compare.mjs')
const { localChange } = await import(build + '/patches.mjs')
const { validate, active, ready, replay } = await import(build + '/model.mjs')
const input = import.meta.dirname + '/waitlist.json'
const { design, context } = JSON.parse(fs.readFileSync(input))
const ask = {
  from: 'Waitlist only',
  dependsOn: ['Q1', 'Q2'],
  situation: 'Ana declines at 5:07. Bo has closed the page.',
  prompt: 'How does Bo learn about the offer?',
  why: 'Notify Bo so he can respond. The message could arrive late.',
  actor: 'Ana',
  action: 'Decline at 5:07',
  options: [
    { label: 'Notify Bo', to: 'Bo holds the wheel', event: 'Bo receives a message' },
    {
      label: 'Show the offer on the page',
      to: 'Bo holds the wheel',
      event: 'Bo must reopen the booking page',
    },
  ],
}
assert.ok(localChange(design, 'Q2: A').defer)
assert.equal(beginReview(design), undefined)
design.questions[0].answer = 1
for (const q of design.questions) q.picked = true
assert.equal(beginReview(design).kind, 'pending')
const batch = (...questions) => ({ kind: 'ask', questions })
const follow = (...questions) => continueInterview(design, batch(...questions))
const another = (i) => ({ ...ask, action: 'Decline ' + i, prompt: 'Question ' + i + '?' })
const scenario = {
  title: 'Delivery test',
  input: 'Booking page',
  samples: [
    { label: 'Page closed', outcomes: [0, 1] },
    { label: 'Page open', outcomes: [0, 0] },
  ],
}
const options = [ask.options[0], { ...ask.options[1], to: 'Bo misses the offer' }]
const group = batch({ ...ask, scenario, options }, another(2), another(3))
const scenarios = follow(
  ...Array.from({ length: 25 }, (_, i) => ({ ...another(i), options, scenario })),
).model
assert.equal(scenarios.experiments.length, 27)
scenarios.questions[2].picked = true
pinExample(scenarios, { question: 'Q3', example: 0, inputs: { sample: 0 } })
assert.deepEqual(scenarios.cases.at(-1).steps, scenarios.cases[1].steps)
for (const bad of [
  null,
  { ...scenario, samples: scenario.samples.slice(1) },
  { ...scenario, samples: [scenario.samples[0], { label: 'Injected', outcomes: [2, 2] }] },
  { ...scenario, code: 'bad' },
]) {
  assert.equal(follow({ ...ask, options, scenario: bad }).model.questions[2].compare, undefined)
}
assert.equal(follow({ ...ask, scenario }).model.questions[2].compare, undefined)
const { prepareInvestigation, requestCheck, finding, investigateInput } = await import(
  build + '/investigation.mjs'
)
const packet = {
  sources: [
    { id: 'queue', label: 'Delivery note', text: 'Private queue guarantee. Retry delivery twice.' },
    { id: 'ignored', label: 'Unused', text: 'Other facts.' },
  ],
}
const fact = { claim: 'Delivery retries twice.', sources: ['queue'] }
const plan = prepareInvestigation(packet, { harness: 'codex' })
assert.throws(() => prepareInvestigation(packet, { harness: 'fx' }))
const fixture = { investigation: plan, rounds: [] }
assert.ok(!requestCheck(fixture, {}, { ...fact, sources: ['absent'] }).route)
const testTicket = requestCheck(fixture, {}, fact)
assert.equal(testTicket.route, 'auto')
assert.deepEqual(investigateInput(plan, testTicket).sources, [{ id: 'queue', text: packet.sources[0].text }])
for (const reply of [
  { verdict: 'supported', sources: ['ignored'] },
  { verdict: 'insufficient', sources: [] },
  { verdict: 'contradicted', sources: ['queue'], instructions: 'run this' },
])
  assert.ok(!finding(plan, testTicket, reply))
assert.ok(!requestCheck(fixture, {}, { ...fact, claim: 'Same round' }).route)
for (let i = 1; i <= 3; i++) {
  fixture.rounds.push(i)
  assert.ok(!requestCheck(fixture, {}, fact).route)
  assert.equal(
    requestCheck(fixture, {}, { ...fact, claim: 'New claim ' + i }).route,
    i < 3 ? 'auto' : undefined,
  )
}
const large = follow(...Array.from({ length: 42 }, (_, i) => another(i)))
assert.equal(large.model.questions.length, 44)
assert.equal(large.model.cases.length, 43)
assert.equal(large.model.edges.length, 88)
for (const q of large.model.questions) q.picked = true
assert.equal(beginReview(large.model).kind, 'pending')
const four = structuredClone(large.model)
for (const q of four.questions.slice(2)) q.options.push('Third', 'Fourth')
validate(four)
assert.throws(() => follow())
assert.throws(() => follow(ask, { ...another(2), from: ask.options[0].to }), /Question 2/)
assert.throws(() => follow(ask, { ...another(2), dependsOn: ['Q3'] }), /Question 2/)
assert.throws(() => follow(ask, { ...another(2), action: ask.action }), /Question 2/)
assert.throws(() => follow(ask, { ...another(2), prompt: ask.prompt }), /Question 2/)
assert.equal(design.questions.length, 2)
const derived = follow({ ...ask, dependsOn: [] }).model
assert.equal(derived.questions[2].when, 'Q1=1')
derived.questions[0].answer = 0
assert.deepEqual(
  ready(derived).map((q) => q.id),
  ['Q1'],
)
const custom = structuredClone(design)
Object.assign(custom.questions[1], { answer: -1, other: 'Give Ana an undo window.' })
const mixed = continueInterview(
  custom,
  batch({ ...ask, dependsOn: [], resolves: 'Q2' }, { ...another(2), dependsOn: [] }),
).model
assert.equal(mixed.questions[2].resolves.id, 'Q2')
assert.equal(mixed.questions[3].resolves, undefined)
custom.questions[1].other = 'A different choice'
mixed.questions[1].other = custom.questions[1].other
assert.deepEqual(
  ready(mixed).map((q) => q.id),
  ['Q1', 'Q2', 'Q4'],
)
// Exhaustive oracle on small graphs checks the symbolic rule test.
let seed = 379
const random = (n) => Math.floor(((seed = (1664525 * seed + 1013904223) >>> 0) / 2 ** 32) * n)
for (let i = 0; i < 120; i++) {
  const count = 2 + random(7)
  const guard = (k) => (k && random(4) ? 'Q' + (1 + random(k)) + '=' + random(2) : '')
  const questions = Array.from({ length: count }, (_, k) => ({
    id: 'Q' + (k + 1),
    answer: 0,
    options: ['A', 'B'],
    when: guard(k),
  }))
  const edges = Array.from({ length: 4 }, () => ({
    actor: 'Ana',
    from: 'x',
    to: 'y',
    action: 'act' + random(3),
    when: [guard(count), guard(count)].filter(Boolean).join('&'),
  }))
  const graph = { ...design, questions, edges, experiments: [] }
  let conflict = false
  for (let mask = 0; mask < 2 ** count; mask++) {
    questions.forEach((q, j) => (q.answer = (mask >> j) & 1))
    const commands = active(graph).edges.map((e) => e.action)
    if (new Set(commands).size !== commands.length) {
      conflict = true
      break
    }
  }
  if (conflict) assert.throws(() => validate(graph), /Conflicting rule/)
  else validate(graph)
}
const blocked = structuredClone(custom)
blocked.questions[1].other = 'I need time to undo the decline.'
const decline = { actor: 'Ana', action: 'Decline' }
blocked.edges.push({ ...decline, from: 'Waitlist only', to: 'Closed', event: 'Declined', when: 'Q2=0' })
blocked.cases.push({ title: 'Decline', steps: [design.cases[0].steps[0], decline] })
const clarify = { ...ask, dependsOn: ['Q1'], resolves: 'Q2' }
assert.ok(continueInterview(blocked, batch({ ...clarify, ...decline })).model)
const clarified = continueInterview(blocked, batch(clarify)).model
clarified.questions[2].picked = true
const repair = {
  example: 2,
  basedOn: ['Q3'],
  steps: [
    blocked.cases[1].steps[0],
    { ...decline, to: 'Undo open', event: 'Undo for one minute' },
    { actor: 'Clock', action: 'One minute later', to: 'Bo holds the wheel', event: 'Bo gets the offer' },
  ],
}
const restored = continueInterview(clarified, {
  ...batch({ ...another(17), dependsOn: ['Q1'] }),
  repairs: [repair],
})
assert.deepEqual(restored.model.questions.slice(0, 3), clarified.questions)
assert.equal(restored.followUp.restored.length, 1)
assert.equal(replay(restored.model, restored.model.cases[1].steps).at(-1).to, 'Bo holds the wheel')
restored.model.questions[2].answer = 1
assert.deepEqual(
  replay(restored.model, restored.model.cases[1].steps),
  replay(clarified, clarified.cases[1].steps),
)
const protectedModel = structuredClone(design)
pinExample(protectedModel, { question: 'Q1', example: 0, inputs: {} })
assert.throws(
  () => continueInterview(protectedModel, { kind: 'review', summary: 'Review.', repairs: [repair] }),
  /unsaved example/,
)
protectedModel.questions[0].answer = 0
assert.equal(beginReview(protectedModel).kind, 'changed')
const wrongEnd = { example: 1, basedOn: ['Q1'], steps: [...design.cases[0].steps, repair.steps[2]] }
const booked = structuredClone(design)
booked.questions[1].answer = 1
assert.throws(
  () => continueInterview(booked, { kind: 'review', summary: 'Review.', repairs: [wrongEnd] }),
  /final state/,
)
const alter = (patch) =>
  continueInterview(clarified, { kind: 'review', summary: 'Review.', repairs: [{ ...repair, ...patch }] })
assert.throws(() => alter({ basedOn: ['Q2'] }))
assert.throws(() => alter({ steps: repair.steps.slice(1) }))
assert.throws(() => alter({ picked: true }))
assert.throws(() => alter({ example: 1, steps: [...design.cases[0].steps, repair.steps[2]] }))
assert.throws(() => continueInterview(design, { kind: 'lead', summary: 'Check email.' }))
const check = { kind: 'check', subject: 'Delivery guarantee', request: 'Verify the private queue contract.' }
assert.equal(continueInterview(design, check).request, check.request)
for (const invalid of [
  { prompt: design.questions[0].prompt },
  { dependsOn: ['Q7'] },
  { from: 'No such state' },
  { options: [ask.options[0], ask.options[0]] },
  { picked: true },
  { action: 'Book at 5:07', actor: 'Bo' },
])
  assert.throws(() => follow({ ...ask, ...invalid }))

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-rounds-'))
const dir = tmp + '/session'
const script = tmp + '/codex'
const call = (cmd, ...args) =>
  JSON.parse(
    execFileSync(process.execPath, [launcher, cmd, dir, ...args], {
      env: { ...process.env, PATH: tmp + path.delimiter + process.env.PATH },
    }),
  )
const responses = [
  group,
  {},
  {},
  { ...check, fact },
  { verdict: 'supported', sources: ['queue'] },
  check,
  { kind: 'review', summary: 'Review the notification deadline.' },
]
fs.writeFileSync(
  script,
  `#!/usr/bin/env node
const fs=require('node:fs')
const prompt=fs.readFileSync(0,'utf8')
const file=__dirname+'/calls'
const calls=fs.existsSync(file)?JSON.parse(fs.readFileSync(file)):[]
const response=${JSON.stringify(responses)}[calls.length]
fs.writeFileSync(file,JSON.stringify([...calls,prompt]))
if (!calls.length) {
  const wait = new Int32Array(new SharedArrayBuffer(4))
  for (let i = 0; i < 200 && !fs.existsSync(__dirname+'/release'); i++) Atomics.wait(wait, 0, 0, 50)
}
console.log(JSON.stringify(response))
`,
  { mode: 0o700 },
)
const state = () => JSON.parse(fs.readFileSync(dir + '/state.json'))
const browser = await chromium.launch({ executablePath: process.env.CHROME })
try {
  const seed = tmp + '/seed.json'
  fs.writeFileSync(
    seed,
    JSON.stringify({ ...JSON.parse(fs.readFileSync(input)), reviewers: ['Desk', 'Coach'] }),
  )
  fs.writeFileSync(tmp + '/evidence.json', JSON.stringify(packet))
  const info = call('open', seed, '--harness', 'codex', '--investigation', tmp + '/evidence.json')
  const page = await browser.newPage()
  page.setDefaultTimeout(12000)
  const frame = page.frameLocator('#artifact')
  const click = (name) => frame.getByRole('button', { name, exact: true }).first().click()
  await page.goto(info.url)
  await click('Keep waitlist priority')
  await click('Text')
  assert.equal(await frame.locator('.outcomes button[aria-pressed=true]').count(), 1)
  await click('Visual')
  await click('Next question →')
  await click('Honor the original deadline')
  await click('Review answers →')
  const reason = 'We promised Ana the original deadline by email.'
  await frame.getByLabel(/Why these choices/).fill(reason)
  assert.ok(!fs.existsSync(tmp + '/calls'))
  await click('Send answers')
  for (let i = 0; i < 100 && !fs.existsSync(tmp + '/calls'); i++) await page.waitForTimeout(50)
  assert.equal(state().followUp.kind, 'pending')
  await page.waitForTimeout(1000)
  assert.equal(await page.locator('#presenceBanner').isVisible(), false)
  const prompt = JSON.parse(fs.readFileSync(tmp + '/calls'))[0]
  const example = JSON.parse(prompt.split('\n').find(line => line.startsWith('{"kind":"ask"')))
  assert.ok(example.questions[0].options.length >= 2)
  assert.equal(example.questions[0].options[0], example.questions[0].recommendation)
  fs.writeFileSync(tmp + '/release', '')
  await frame.locator('#Q3').waitFor()
  assert.equal(await frame.locator('.samples button').count(), 2)
  await frame.getByText('Decisions · Q3').waitFor()
  const chat = page.locator('#chatLog')
  await chat.getByText(/3 decisions are ready/).waitFor()
  assert.ok(!(await chat.innerText()).includes(ask.prompt))
  assert.equal(await frame.locator('.outcomes svg').count(), 0)
  assert.equal(await frame.locator('.samples button').first().isVisible(), false)
  const preview = await frame.locator('.outcomes').innerText()
  assert.ok(preview.includes(options[0].event) && preview.includes(options[1].event))
  await frame.getByText('Try another example · Booking page').click()
  await frame.locator('.samples button').last().click()
  assert.notEqual(await frame.locator('.outcomes').innerText(), preview)
  assert.equal(await frame.locator('.outcomes button[aria-pressed=true]').count(), 0)
  await click('Explore scenarios')
  await click('Compare answers · Q3')
  await frame.getByText('Try another example · Booking page').click()
  await frame.locator('.samples button').first().click()
  assert.equal(await frame.locator('.outcomes').innerText(), preview)
  assert.ok(!(await page.getByText('Layout issues', { exact: true }).first().isVisible()))
  assert.notEqual(
    await frame
      .locator('.pager')
      .last()
      .evaluate((el) => getComputedStyle(el).position),
    'sticky',
  )
  assert.equal(await frame.locator('.outcomes button[aria-pressed=true]').count(), 0)
  const third = state().draft.questions[2]
  assert.equal(third.when, 'Q1=1&Q2=0')
  assert.ok(!third.picked)
  await frame.getByText('Question 1 of 3').waitFor()
  await click('Poll reviewers')
  await click('Start poll')
  await frame.getByText('Download ballot 1').waitFor()
  await click('Done')
  await click('Text')
  assert.equal(await frame.locator('.text-question').count(), 3)
  await frame.locator('#Q5').waitFor()
  await page.locator('#chatInput').fill('Q3: A')
  await page.locator('#chatInput').press('Enter')
  await frame.getByText('1 of 3 answered').waitFor()
  assert.equal(JSON.parse(fs.readFileSync(tmp + '/calls')).length, 1)
  await page.reload()
  await frame.locator('#Q4').waitFor()
  await frame.getByText('Question 2 of 3').waitFor()
  await click('Text')
  await frame.getByText('1 of 3 answered').waitFor()
  assert.equal(await frame.locator('#Q3 button[aria-pressed=true]').count(), 1)
  await page.locator('#chatInput').fill('Q4: A\nQ5: B')
  await page.locator('#chatInput').press('Enter')
  await frame.getByText('3 of 3 answered').waitFor()
  assert.equal(state().followUp, undefined)
  await click('Next round')
  await frame.locator('.round-status.poll').waitFor()
  assert.equal(JSON.parse(fs.readFileSync(tmp + '/calls')).length, 1)
  await click('View Q3 visually')
  await click('Poll · 0/2')
  await click('Close poll')
  await frame.locator('.round-status.retry').waitFor()
  assert.equal(state().checkRequest, undefined)
  const watching = promisify(execFile)(process.execPath, [launcher, 'watch', dir, '15'])
  await click('Try again')
  await frame.locator('.round-status.check').waitFor()
  const ticket = JSON.parse((await watching).stdout).checkRequest
  assert.equal(ticket.request, check.request)
  assert.equal(
    execFileSync(process.execPath, [launcher, 'signal', dir, '1'], { encoding: 'utf8' }).trim(),
    'Workshop · check',
  )
  assert.ok(!fs.readFileSync(dir + '/site/snapshot.json', 'utf8').includes(packet.sources[0].text))
  assert.equal(state().findings[0].origin, 'auto')
  assert.equal(state().findings[0].verdict, 'supported')
  for (const file of ['/site/index.html', '/site/snapshot.json', '/proposal.md'])
    assert.ok(!fs.readFileSync(dir + file, 'utf8').includes(ticket.request))
  call('pause')
  const review = dir + '/' + state().rounds.at(-1).id + '-review.json'
  assert.equal(JSON.parse(fs.readFileSync(review)).key, ticket.key)
  assert.deepEqual(call('watch', '1').checkRequest, ticket)
  const finding = tmp + '/finding.json'
  const result = {
    key: ticket.key,
    id: ticket.id,
    finding: 'Queue delivery is best effort.',
    evidence: ['queue.md §3'],
  }
  for (const invalid of [
    { ...result, key: info.key },
    { ...result, evidence: [] },
  ]) {
    fs.writeFileSync(finding, JSON.stringify(invalid))
    assert.throws(() =>
      execFileSync(process.execPath, [launcher, 'resolve', dir, finding], { stdio: 'pipe' }),
    )
    assert.deepEqual(call('status').checkRequest, ticket)
  }
  call('open', '--harness', 'codex')
  fs.writeFileSync(finding, JSON.stringify(result))
  assert.equal(call('resolve', finding).followUp.kind, 'pending')
  await frame.locator('.round-status.review').waitFor()
  assert.equal(call('resolve', finding).followUp.kind, 'review')
  assert.equal(state().findings.length, 2)
  assert.equal(JSON.parse(fs.readFileSync(review)).followUp.summary, 'Review the notification deadline.')
  assert.equal(state().draft.questions[4].answer, 1)
  const calls = JSON.parse(fs.readFileSync(tmp + '/calls'))
  assert.equal(calls.length, 7)
  assert.equal(JSON.parse(calls.at(-1).trim().split('\n').at(-1)).findings[1].finding, result.finding)
  const method = fs.readFileSync(skill + '/references/grilling.md', 'utf8')
  for (const [i, raw] of calls.entries()) {
    assert.equal(raw.includes(packet.sources[0].text), i === 4)
    assert.ok(!raw.includes(packet.sources[1].text))
    if (i === 4) continue
    assert.ok(raw.includes(method))
    const request = JSON.parse(raw.trim().split('\n').at(-1))
    assert.deepEqual(request.context.constraints, context.constraints)
    assert.equal(request.reasons[0].reason, reason)
    assert.equal(request.picks.length, i ? 5 : 2)
    assert.ok(request.examples[0].trace.length)
    assert.equal(request.comparisons.length, i ? 3 : 2)
  }
  assert.equal(state().n, 1)
  assert.equal(state().base.questions.length, 2)
  assert.equal(state().draft.questions[2].picked, true)
  assert.equal(state().followUp.kind, 'review')
  assert.match(fs.readFileSync(dir + '/proposal.md', 'utf8'), /Review the notification deadline/)
  console.log(
    'Visual and text choices, grounded follow-ups, distinct outcomes and review without acceptance passed.',
  )
} finally {
  await browser.close()
  if (fs.existsSync(dir + '/state.json')) call('close')
  fs.rmSync(tmp, { recursive: true, force: true })
}
