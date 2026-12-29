import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { test } from 'node:test'
import { chromium } from 'playwright'

const skill = path.resolve(import.meta.dirname, '../../skills/workshop')
const build = execFileSync(process.execPath, [skill + '/scripts/workshop.mjs', 'prepare'], { encoding: 'utf8' }).trim()
const { requests, illustrations, illustrationInput, illustrationTarget, exampleRequest } = await import(build + '/illustrations.mjs')
const { listenerActive } = await import(build + '/responder.mjs')
const { run } = await import(build + '/session.mjs')
const { check, apply, localChange } = await import(build + '/patches.mjs')
const { continueInterview, grounding, interviewInput } = await import(build + '/grilling.mjs')
const { ready, clearInactivePicks, prerequisites } = await import(build + '/model.mjs')
const { pollCommand, stale } = await import(build + '/polls.mjs')
const { invalidate, nextBrief, finalBrief } = await import(build + '/brief.mjs')
const { sections } = await import(build + '/sections.mjs')
const { bindings } = await import(build + '/figma.mjs')
const { recordFinding, scopedDecisions } = await import(build + '/focused.mjs')
const title = 'Fixing results'
const first = {
  id: 'Q1', prompt: 'Should this correction apply to later matches?',
  options: ['Ask before reusing', 'Fix only this result', 'Apply automatically'],
  recommendation: 'Fix only this result', why: 'One correction may be an exception.',
}
const second = { id: 'Q2', prompt: 'Allow undo?', recommendation: 'Yes, for a day', why: 'Catch mistakes.' }

test('Workshop ships the pinned MIT method privately, including its license', () => {
  const hash = (value) => createHash('sha256').update(value).digest('hex')
  const method = fs.readFileSync(build + '/grilling.md', 'utf8')
  assert.equal(method, fs.readFileSync(skill + '/references/grilling.md', 'utf8'))
  assert.equal(hash(method), 'a146842ed93ca43d833550fa9adf02e58cb63c83fea9d4b4522995b82242d4e2')
  const notice = fs.readFileSync(build + '/NOTICE.txt', 'utf8')
  assert.equal(hash(notice.slice(notice.lastIndexOf('MIT License\n\nCopyright (c) 2026 Matt Pocock'))),
    '0e7ac423bf2c6e223b7c5b156f8cf72da49d748e56a1641402c31f22ad07dbb5')
  assert.ok(fs.readFileSync(build + '/assets/NOTICE.txt', 'utf8').includes(notice))
  assert.deepEqual(fs.readdirSync(skill + '/references', { recursive: true }).filter((s) => s.endsWith('SKILL.md')), [])
})

test('a round has no required simulation, assumed pick or positional yes', () => {
  const m = check({ title, questions: [first, second] })
  assert.equal(m.start, undefined)
  assert.deepEqual(m.cases, [])
  assert.ok(localChange(m, 'yes').defer)
  assert.equal(localChange(m, 'Q1: yes').answer, 1)
  assert.equal(localChange(m, 'Q1: yes, except weekends'), undefined)
  assert.equal(localChange(m, 'Q1: why?'), undefined)
  const moved = apply(m, [['/questions/0/options', [...first.options.slice(1), first.options[0]]]])
  assert.equal(localChange(moved, 'Q1:yes').answer, 0)
  assert.throws(() => check({ title, questions: [{ ...first, recommendation: 'Unknown' }] }))
  assert.throws(() => check({ title, views: ['Replay'] }))
  m.questions[0].picked = true
  assert.equal(localChange(m, 'yes').pick, 'Q2')
  m.questions[1].picked = true
  const ask = { kind: 'ask', questions: [
    { prompt: 'May a teammate undo it?', recommendation: 'Only the editor', why: 'Shared access is limited.', dependsOn: ['Q2'] },
  ] }
  const next = continueInterview(m, ask).model
  assert.equal(next.questions[2].when, 'Q2=0')
  assert.deepEqual(next.edges, [])
  assert.deepEqual(interviewInput(next).states, [])
  Object.assign(next.questions[1], { answer: -1, other: 'Only before publication' })
  assert.deepEqual(ready(next).map((q) => q.id), ['Q1', 'Q2'])
  const custom = interviewInput(next).picks[1]
  assert.equal(custom.other, 'Only before publication')
  assert.deepEqual(custom.offeredOptions, next.questions[1].options)
  assert.equal(custom.recommendation, second.recommendation)
  assert.equal(custom.choice, undefined)
  assert.throws(() => continueInterview(m, { ...ask, questions: [{ ...ask.questions[0], dependsOn: ['Q3'] }] }))
})

test('custom prerequisites depend on the exact answers without claiming clarification', () => {
  const a = { id: 'Q1', other: 'Only before publication.' }
  const b = { id: 'Q2', other: 'Keep my edit history.' }
  const m = check({ title, questions: [
    { ...first, ...a, answer: -1, picked: true },
    { ...second, ...b, answer: -1, picked: true },
    { ...first, id: 'Q3', picked: true },
  ] })
  const ask = {
    prompt: 'Should the history include drafts?', recommendation: 'Include drafts',
    options: ['Only final changes', 'Include drafts', 'Choose per document'],
    why: 'Recover earlier work.', dependsOn: ['Q1', 'Q2', 'Q3'],
  }
  const follow = (q) => continueInterview(m, { kind: 'ask', questions: [q] }).model
  const next = follow(ask)
  const child = next.questions[3]
  assert.equal(child.when, 'Q3=1')
  assert.deepEqual(child.requiresOther, [a, b])
  assert.equal(interviewInput(next).picks[0].clarifiedBy, undefined)
  assert.equal(localChange(next, 'Q4: yes').answer, 1)
  assert.deepEqual(child.options, ask.options)
  assert.throws(() => apply(next, [['/questions/3/requiresOther', [b]]]))
  assert.throws(() => follow({ ...ask, dependsOn: ['Q4'] }))
  assert.throws(() => follow({ ...ask, resolves: 'Q3' }))
  const clarified = follow({ ...ask, resolves: 'Q1' })
  assert.deepEqual(clarified.questions[3].requiresOther, [b])
  assert.deepEqual(clarified.questions[3].resolves, a)
  assert.equal(interviewInput(clarified).picks[0].clarifiedBy, 'Q4')
  assert.deepEqual(prerequisites(clarified.questions[3]).sort(), ask.dependsOn)
  child.picked = true
  const nested = continueInterview(next, { kind: 'ask', questions: [
    { ...ask, prompt: 'Should drafts expire?', dependsOn: ['Q4'] },
  ] }).model
  nested.questions[4].picked = true
  for (const index of [0, 1]) {
    const edited = structuredClone(nested)
    edited.questions[index].other += ' Except on weekends.'
    clearInactivePicks(edited)
    assert.deepEqual(ready(edited).map(q => q.id), ['Q1', 'Q2', 'Q3'])
    assert.deepEqual(interviewInput(edited).picks.map(q => q.id), ['Q1', 'Q2', 'Q3'])
    edited.questions[index].other = nested.questions[index].other
    assert.equal(ready(edited).at(-1).id, 'Q4')
    assert.ok(edited.questions.slice(3).every(q => !q.picked))
  }
})

test('illustrations can add an interaction but cannot edit a Grilling round', () => {
  const m = check({ title, questions: [first, second] })
  assert.deepEqual(requests(m).map(q => [q.subject, q.id]), [[title, 'Q1']])
  const before = JSON.stringify(m)
  const screens = first.options.map((_, option) => ({
    option, status: 'Preview ' + option, message: 'Review this correction.',
    actions: [{ label: 'Cancel', result: 'Correction discarded.', changedResult: 'Nothing sent.' }],
  }))
  const scene = { id: first.id, request: 'Correct a match', screens }
  const saved = illustrations(m, { scenes: [scene] })
  assert.equal(saved.Q1.screens.length, first.options.length)
  assert.deepEqual(requests(m, saved), [])
  assert.equal(requests({ ...m, title: 'A different project' }, saved)[0].subject, 'A different project')
  for (const bad of [
    { ...scene, recommendation: 'New' },
    { ...scene, screens: screens.slice(1) },
    { ...scene, screens: [...screens].reverse() },
    { ...scene, whatIf: 'What if a second match appears?' },
    { ...scene, screens: screens.map(s => ({ ...s, picked: true })) },
    { ...scene, screens: screens.map(s => ({ ...s, status: 'Identical' })) },
  ]) assert.deepEqual(illustrations(m, { scenes: [bad] }), {})
  assert.equal(JSON.stringify(m), before)
  assert.equal(illustrationTarget({ selector: 'div#illustration-Q1-0 > button' }), 'Q1')
  const annotation = { selector: 'section#illustration-Q1', tag: 'section', prompt: 'Add a heading' }
  assert.equal(illustrationTarget(annotation), 'Q1')
  assert.equal(exampleRequest(annotation), undefined)
  assert.equal(exampleRequest({ tag: 'button', prompt: 'Show another example for Q1' }), 'Q1')
  const edited = apply(m, [['/questions/0/why', 'New reasoning']])
  assert.equal(requests(edited, saved)[0].id, 'Q1')
})

test('a pending review has to renew its listener and loses presence on pause', (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-presence-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const file = dir + '/listener.json'
  assert.equal(listenerActive(dir), false)
  fs.writeFileSync(file, JSON.stringify({ pid: process.pid }))
  assert.equal(listenerActive(dir), true)
  fs.utimesSync(file, 0, 0)
  assert.equal(listenerActive(dir), false)
  fs.utimesSync(file, new Date(), new Date())
  fs.writeFileSync(dir + '/pause', '')
  assert.equal(listenerActive(dir), false)
})

test('ballots bind the exact question even without replay', () => {
  const state = { reviewers: ['Editor'], n: 1 }
  const m = check({ title })
  assert.throws(() => pollCommand(state, m, { action: 'start', question: 'Brief' }))
  const round = check({ title, questions: [first] })
  pollCommand(state, round, { action: 'start', question: 'Q1' })
  const [ballot] = state.polls
  assert.deepEqual(ballot.card.options, first.options)
  assert.equal(stale(ballot, round), false)
  round.questions[0].options.reverse()
  assert.equal(stale(ballot, round), true)
})

test('only affected sections and their dependents reopen', () => {
  const brief = '## Changes\nOne item.\n## Undo\nOne day.'
  const [a, b] = sections(brief)
  const m = check({ title, questions: [
    { ...first, section: a.id, picked: true },
    { ...second, section: b.id, picked: true },
    { ...second, id: 'Q3', section: b.id, picked: true, when: 'Q1=1' },
  ] })
  assert.deepEqual([...invalidate(m, brief, brief.replace('One item', 'All items'))], ['Q1', 'Q3'])
  assert.ok(m.questions[1].picked)
})

test('a design source and dissent stay attributable without an interview', () => {
  const source = { id: 'S1', prompt: 'Button state', passage: 'Edit', reference: { label: 'Library', revision: 'R2' } }
  const base = check({ title, sources: [source] })
  const url = 'https://www.figma.com/design/abcdefghijklmnopqrstuv?node-id=1-2'
  assert.ok(bindings(base, ['S1=' + url]).S1)
  const state = { base, brief: 'Edit', n: 1 }
  const note = { id: crypto.randomUUID(), question: 'S1', text: 'Disabled state is missing', source: 'Workshop', group: 'Tests', disposition: 'Objection' }
  nextBrief(state, { brief: 'Edit', notes: [note] })
  assert.equal(state.notes[0].sourceRevision, 'R2')
  assert.throws(() => nextBrief(state, { brief: 'Edit', notes: [] }))
  recordFinding(state, { question: 'S1', topic: 'State', decision: 'Investigate', open: true, reason: '', example: '' })
  assert.equal(scopedDecisions(state)[0].stale, false)
  base.sources[0].reference.revision = 'R3'
  assert.equal(scopedDecisions(state)[0].stale, true)
  assert.match(finalBrief(state), /Disabled state is missing/)
})

async function open(t, input) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'brief-first-'))
  const dir = root + '/work'
  fs.writeFileSync(root + '/input.json', JSON.stringify(input))
  const call = (cmd, arg) => run(cmd, dir, arg)
  const info = await call('open', root + '/input.json')
  const browser = await chromium.launch({ executablePath: process.env.CHROME })
  const page = await browser.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.setDefaultTimeout(6000)
  t.after(async () => {
    await browser.close()
    await call('close')
    fs.rmSync(root, { recursive: true, force: true })
    assert.deepEqual(errors, [])
  })
  await page.goto(info.url)
  const frame = page.frameLocator('#artifact')
  const click = (name) => frame.getByRole('button', { name, exact: true }).first().click()
  return { page, frame, call, click, state: () => JSON.parse(fs.readFileSync(dir + '/state.json')) }
}

test('an example can be tried and declined without selecting an answer or changing the interview', async (t) => {
  const design = { title, focus: 'Interview', questions: [first] }
  const { frame, page, call, state } = await open(t, { brief: title, design })
  const original = state()
  const changed = { status: 'Changed', message: 'Saved data unavailable.' }
  const scene = { id: first.id, request: 'Correct a match', whatIf: 'If offline?', screens:
    first.options.map((_, option) => ({
      option, status: 'Preview ' + option, message: 'Review this correction.', changed,
      actions: [{ label: 'Cancel', result: 'Correction discarded.', changedResult: 'Nothing sent.' }],
    })) }
  const raw = { scenes: [scene], changes: [['/questions/0/prompt', 'Rewritten']] }
  await call('illustrate', { key: 'old', raw })
  assert.equal(state().illustrations, undefined)
  await call('illustrate', { key: original.key, raw })
  await page.reload()
  await frame.getByRole('button', { name: 'Cancel', exact: true }).first().click()
  await frame.getByText('Correction discarded.').waitFor()
  assert.deepEqual(await frame.locator('.example-heading h3, .answer-label').allTextContents(), ['Example', 'Your answer'])
  assert.match(await frame.locator('#illustration-Q1-0').innerText(), /Correction discarded/)
  assert.equal(await frame.locator('.example-views').count(), 0)
  await frame.getByRole('button', { name: 'If offline?' }).click()
  assert.equal(await frame.getByText('Saved data unavailable.').count(), first.options.length)
  await frame.getByRole('button', { name: 'Cancel', exact: true }).first().click()
  await frame.getByText('Nothing sent.').waitFor()
  assert.equal(await frame.locator('.pick[aria-pressed=true]').count(), 0)
  assert.deepEqual(await frame.locator('.answer .pick .option-text').allTextContents(), first.options)
  assert.deepEqual(state().base, original.base)
  assert.equal(state().key, original.key)
  assert.equal(state().rounds.length, 0)
  const event = call('next', 8)
  await frame.getByRole('button', { name: 'Try a different example' }).click()
  const request = await event
  assert.equal(exampleRequest(request.pending[0]), first.id)
  await call('illustrate', { key: request.key, raw, id: first.id })
  assert.deepEqual(state().base, original.base)
})

test('the three examples carry the same inputs across alternatives and leave the actual choices alone', async t => {
  const questions = [first, { ...first, id: 'Q2', prompt: 'Group corrections by status?' },
    { ...first, id: 'Q3', prompt: 'When should corrections be visible?' }]
  const design = { title, focus: 'Interview', questions }
  const { page, frame, call, state } = await open(t, { brief: title, design })
  const original = state()
  const paths = fn => first.options.map((label, option) => ({ label, option, ...fn(option) }))
  const layout = {
    kind: 'layout', id: 'Q1', task: 'Check the reference.', panel: 'Reference', main: { title },
    summary: '1 change', rows: [{ label: 'Index', value: 'Corrected' }],
    paths: paths(i => ({ rest: ['rail', 'visible', 'button'][i], wide: i === 2 ? 'page' : 'dock', narrow: ['drawer','dock','page'][i] })),
  }
  const doc = {
    kind: 'document', id: 'Q2', task: 'Find the correction.', items: [{ title }, { title: 'Reference' }],
    paths: paths(i => ({ marks: i === 2 ? [{ section: 'Draft' }, { section: 'Draft' }]
      : [{ tag: i ? 'Proposed' : 'Open' }, { tag: 'Open' }] })),
  }
  const flow = {
    kind: 'flow', id: 'Q3', task: 'Check who sees an edit.', fields: ['Reader'], events: ['Edit', 'Publish'],
    paths: paths(i => ({ states: [
      { name: 'Original', values: ['Before'] },
      { name: 'Edited', values: [['Draft', 'Before', 'Revised'][i]] },
      { name: 'Published', values: ['Revised'] },
    ] })),
  }
  const model = original.base
  const data = illustrationInput(model, original, requests(model))
  assert.equal(data.brief, title)
  assert.deepEqual(data.agenda.map(q => q.prompt), questions.map(q => q.prompt))
  for (const invalid of [
    { ...layout, paths: layout.paths.slice(1) },
    { ...doc, items: doc.items.slice(1) },
    { ...flow, recommendation: 'Rewrite it' },
    { ...flow, fields: ['Reader', 'Editor'] },
    { ...flow, events: ['Edit'] },
    { ...flow, paths: paths(() => ({ states: flow.paths[0].states })) },
  ]) assert.deepEqual(illustrations(model, { scenes: [invalid] }), {})
  await call('illustrate', { key: original.key, raw: { scenes: [layout, doc, flow] } })
  await page.reload()
  const stage = frame.locator('.try-stage')
  const press = name => stage.getByRole('button', { name, exact: true }).click()
  const go = id => frame.locator('.round-agenda button').nth(id - 1).click()
  const draft = stage.getByLabel('Example draft')
  await stage.getByText('1 change').waitFor()
  assert.equal(await stage.locator('.try-panel').count(), 0)
  const overlap = () => stage.evaluate(root => {
    const rect = name => root.querySelector(name).getBoundingClientRect()
    return rect('.try-panel').left < rect('.try-main').right - 1
  })
  await draft.fill('Private note')
  await stage.locator('.try-main button').click()
  await stage.locator('[data-position=drawer]').waitFor()
  assert.ok(await overlap())
  await press('Wide')
  await stage.locator('[data-position=dock]').waitFor()
  assert.ok(!(await overlap()))
  await press(first.options[2])
  await stage.locator('[data-position=page]').waitFor()
  await press('Back')
  assert.equal(await draft.inputValue(), 'Private note')
  await go(2)
  await press(first.options[1])
  await press('Markdown')
  assert.match(await stage.locator('pre').textContent(), /\*\*Proposed\*\*/)
  await press(first.options[2])
  assert.match(await stage.locator('pre').textContent(), /## Draft/)
  await go(3)
  await press('Edit')
  await press(first.options[2])
  await press('Code')
  assert.match(await stage.locator('code').textContent(), /current\["Reader"\] = "Revised"/)
  await press('Preview')
  assert.match(await stage.innerText(), /Revised/)
  await press('States')
  await press('Publish')
  await stage.getByText('No change after Publish').waitFor()
  assert.equal(await stage.locator('del').count(), 0)
  await go(1)
  assert.equal(await draft.inputValue(), 'Private note')
  await go(3)
  assert.equal(await stage.locator('[aria-current=step]').innerText(), 'Published')
  assert.deepEqual(await frame.locator('.answer .pick .option-text').allTextContents(), first.options)
  assert.equal(await frame.locator('.answer .pick[aria-pressed=true]').count(), 0)
  assert.deepEqual(state().base, model)
  assert.deepEqual(state().draft, original.draft)
  assert.equal(state().rounds.length, 0)
})

test('a conversation state chart can be explored without changing answers, the question or its example', async t => {
  const { page, frame, call, state } = await open(t, { brief: title, design: { title, focus: 'Interview', questions: [first, second] } })
  const before = state()
  const field = frame.getByLabel('Your own answer')
  await field.fill('Only if I ask')
  const event = call('next', 8)
  await page.locator('#chatInput').fill('Can I see this as a state chart?')
  await page.locator('#chatInput').press('Enter')
  const { key } = await event
  const response = { key, reply: 'Explore the correction.', chart: [
    { from: 'Waiting', action: 'Send correction', to: 'Shared' },
    { from: 'Shared', action: 'Confirm', to: 'Accepted' },
    { from: 'Shared', action: 'Revise', to: 'Waiting' },
  ] }
  await assert.rejects(call('reply', { ...response, changes: [['/questions/0/prompt', 'New?']] }), /separately/)
  await assert.rejects(call('reply', { ...response, answers: [{ id: 'Q1', quote: 'chart' }] }), /separately/)
  await call('reply', response)
  const chart = frame.getByRole('region', { name: 'State chart' })
  await chart.locator('svg').waitFor()
  await chart.getByRole('button', { name: 'Send correction' }).click()
  await chart.getByText('Current state · Shared').waitFor()
  await chart.getByRole('button', { name: 'Revise' }).click()
  await chart.getByText('Current state · Waiting').waitFor()
  assert.equal(await field.inputValue(), 'Only if I ask')
  for (const k of ['base', 'draft', 'key', 'illustrations', 'brief']) assert.deepEqual(state()[k], before[k])
  await frame.locator('.round-agenda button').last().click()
  assert.equal(await chart.count(), 0)
})

test('edit and brainstorm on a long brief, then reload without a synthetic decision', async (t) => {
  const brief = 'Original request\n\n' + 'A long paragraph. '.repeat(800) + 'The end.'
  const { page, frame, click, state } = await open(t, { brief })
  const editor = frame.locator('.ProseMirror')
  await editor.waitFor()
  await editor.locator('p').first().click()
  await page.keyboard.press('Home')
  await page.keyboard.type('Edited ')
  await click('Brainstorm together')
  const dialog = frame.locator('dialog[open]')
  await dialog.getByLabel('Sticky note').fill('Allow exceptions')
  await click('Add sticky · Brief')
  await dialog.getByRole('button', { name: 'Save draft' }).click()
  await dialog.locator('.modal-head button.primary').waitFor({ state: 'hidden' })
  await page.reload()
  await editor.waitFor()
  assert.equal(state().originalBrief, brief)
  assert.match(state().brief, /The end\.$/)
  assert.equal(state().notes[0].question, 'Brief')
  assert.deepEqual(state().base.questions, [])
  assert.deepEqual(state().base.cases, [])
})

test('shared input changes the preview only, private answers survive format and reload', async (t) => {
  const experiment = {
    id: 'Later', title: 'Try a correction', hint: 'The next two items have different errors.',
    vars: [{ name: 'edited', value: 0 }], formulas: [], sliders: [],
    draw: ["rect(10,10,edited == 0 ? 40 : (Q1 + 1) * 40,60,'ice')"],
    buttons: [{ label: 'Apply correction', enabled: 'edited == 0', changes: [{ name: 'edited', expression: '1' }] }],
    output: "edited == 0 ? 'Original' : (Q1 == 0 ? 'Ask' : Q1 == 1 ? 'Unchanged' : 'Corrected') + ' · unrelated item unchanged'",
  }
  const design = { title, focus: 'Interview', questions: [{ ...first, compare: 'Later', situation: 'A corrected match appears again.' }, second], experiments: [experiment] }
  const model = check(design)
  const change = ['/experiments/0/title', 'Edited visual']
  assert.deepEqual(apply(model, [change]).questions, model.questions)
  for (const [field, value] of Object.entries({ prompt: 'Rewritten?', why: 'New reason',
    options: [...first.options].reverse(), recommendation: first.options[0] })) {
    assert.throws(() => apply(model, [change, ['/questions/0/' + field, value]]), /visual edit/)
  }
  const { page, frame, click, state } = await open(t, { brief: title, design })
  const order = (node) => [...node.querySelectorAll('h2,h4,p,.outcomes')].map(el => el.textContent)
  const checkRecommendation = async area => {
    const options = area.locator('.pick')
    const badge = area.getByText('Recommended', { exact: true })
    await badge.waitFor()
    const recommended = options.filter({ hasText: 'Recommended' })
    assert.equal(await recommended.locator('.option-text').textContent(), first.recommendation)
    assert.equal(await recommended.getAttribute('aria-pressed'), 'false')
    assert.ok((await recommended.getAttribute('aria-describedby')).split(' ').includes(await badge.getAttribute('id')))
    assert.ok(await options.locator('.option-text').evaluateAll(labels =>
      labels.length > 0 && labels.every(label => getComputedStyle(label).fontWeight === '400')))
  }
  await checkRecommendation(frame.locator('.guided'))
  const visual = await frame.locator('.guided').evaluate(order)
  assert.ok(visual.indexOf('A corrected match appears again.') < visual.findIndex(s => s.includes('My recommendation')))
  assert.deepEqual(visual.slice(-2).map(s => s.includes('My recommendation')), [false, true])
  assert.equal(await frame.locator('.shared-preview svg').count(), 1)
  assert.equal(await frame.locator('.outcomes svg').count(), 0)
  assert.equal(await frame.getByText(/Original/).count(), 1)
  await click('Apply correction')
  assert.equal(await frame.locator('.shared-preview svg').count(), 0)
  assert.equal(await frame.locator('.outcomes svg').count(), 3)
  assert.equal(await frame.getByText(/unrelated item unchanged/).count(), 3)
  assert.equal(await frame.locator('.pick[aria-pressed=true]').count(), 0)
  const answer = 'Yes, except for shared work'
  await frame.getByLabel('Your own answer').fill(answer)
  await click('Text')
  await frame.getByLabel('Q1 your own answer').waitFor()
  await checkRecommendation(frame.locator('article#Q1'))
  const text = await frame.locator('article#Q1').evaluate(order)
  assert.equal(text[1], 'A corrected match appears again.')
  assert.match(text[2], /Ask before reusing/)
  assert.match(text[3], /My recommendation/)
  await page.waitForFunction(() => Object.entries(sessionStorage).some(([key, value]) =>
    key.startsWith('workshop:unsaved:') && JSON.parse(value).interview?.textMode))
  await page.reload()
  assert.equal(await frame.getByLabel('Q1 your own answer').inputValue(), answer)
  await click('Visual')
  assert.equal(await frame.getByLabel('Your own answer').inputValue(), answer)
  assert.ok(!state().base.questions[0].picked && !state().draft)
  const peer = await page.context().browser().newPage()
  try {
    await peer.goto(page.url())
    const other = peer.frameLocator('#artifact')
    await other.locator('#Q1').waitFor({ timeout: 6000 })
    assert.equal(await other.locator('.pick[aria-pressed=true]').count(), 0)
    assert.equal(await other.getByLabel('Your own answer').inputValue(), '')
    assert.equal(await peer.evaluate(() => JSON.stringify(sessionStorage).includes('except for shared work')), false)
  } finally {
    await peer.close()
  }
})

test('a single control and a full flow keep the step with the note before grilling', async (t) => {
  const control = {
    id: 'Button', title: 'Publish control', hint: 'Single state',
    vars: [], formulas: [], draw: [], sliders: [], buttons: [], output: "'Disabled'",
  }
  const flow = {
    ...control, id: 'Journey', title: 'Publishing flow', vars: [{ name: 'step', value: 0 }],
    buttons: [
      { label: 'Preview post', enabled: 'step == 0', changes: [{ name: 'step', expression: '1' }] },
      { label: 'Simulate publish', enabled: 'step == 1', changes: [{ name: 'step', expression: '2' }] },
    ],
    output: "step == 0 ? 'Draft post' : step == 1 ? 'Preview ready' : 'Published in simulation'",
  }
  const design = { title, experiments: [control, flow] }
  const { frame, click, state } = await open(t, { brief: title, design })
  const dialog = frame.locator('dialog[open]')
  for (const exp of [control, flow]) {
    await click('Try ' + exp.title + ' →')
    if (exp === flow) {
      await click('Preview post')
      await click('Simulate publish')
      await frame.getByText('Published in simulation').waitFor()
    } else await frame.getByText('Disabled', { exact: true }).waitFor()
    await click('Sticky notes')
    await dialog.getByLabel('Sticky note').fill('Check the state of ' + exp.title)
    await click('Add sticky · Brief')
    await dialog.getByRole('button', { name: 'Save draft' }).click()
    await dialog.locator('.modal-head button.primary').waitFor({ state: 'hidden' })
    await dialog.getByRole('button', { name: 'Close' }).click()
  }
  assert.deepEqual(state().notes.map((n) => n.artifact), ['Button', 'Journey'])
  assert.equal(state().notes[1].inputs.step, 2)
  assert.equal(state().notes[1].shareWithFigJam, false)
  assert.deepEqual(state().base.questions, [])
})

test('even a unanimous poll leaves the product decision with the owner', () => {
  const base = check({ title, questions: [first] })
  const state = { base, n: 1, brief: 'Help correct mistakes.', reviewers: ['Editor', 'Reviewer'] }
  pollCommand(state, base, { action: 'start', question: 'Q1' })
  const [poll] = state.polls
  for (const { slot } of poll.slots) {
    pollCommand(state, base, {
      action: 'reply', poll: poll.id,
      response: { slot, basis: poll.basis, vote: 2, reason: 'Avoid repeated corrections.' },
    })
  }
  pollCommand(state, base, { action: 'close', poll: poll.id })
  const packet = finalBrief(state)
  assert.equal(packet.match(/Voting ended · advisory/g)?.length, 2)
  assert.ok(packet.includes('Q1 · ' + first.prompt))
  assert.ok(!base.questions[0].picked)
  assert.deepEqual(interviewInput(base).picks, [])
  assert.doesNotMatch(packet, /## Answers kept for review/)
  assert.match(packet, /No permission to implement/)
})

for (const target of ['Brief', 'S1']) {
  test('a focused reply on ' + target + ' can be revisited before recording an outcome', async (t) => {
    const source = { id: 'S1', prompt: 'Edit button', passage: 'Edit', reference: { label: 'Library', revision: 'R2' } }
    const design = { title, sources: target === 'Brief' ? [] : [source] }
    const passage = 'Edit the saved results. '.repeat(40) + 'Except when the student is reconnecting.'
    const { page, frame, click, call, state } = await open(t, { brief: target === 'Brief' ? passage : 'Edit', design })
    const dialog = frame.locator('dialog[open]')
    await page.setViewportSize({ width: 1440, height: 960 })
    if (target === 'S1') await click('Library')
    else await frame.locator('.ProseMirror p').first().selectText()
    await click('Grill selection')
    const received = page.waitForResponse((r) => r.url().endsWith('/prompts') && r.request().method() === 'POST')
    await click('Ask for an example')
    assert.ok((await received).ok())
    const { key, pending } = await call('next', 8)
    assert.equal(pending[0].prompt.split('\n')[0], 'Focused grill · ' + target)
    if (target === 'Brief') assert.equal(pending[0].prompt.split('\n')[1], 'Scope · ' + JSON.stringify(passage))
    const reply = 'What if the editor loses access before saving?'
    await call('reply', { key, reply, changes: [] })
    assert.equal(state().rounds.at(-1).question, target)
    await dialog.locator('.grill-answer').getByText(reply).waitFor()
    await click('Back without recording')
    await click('Final brief ↗')
    await dialog.getByText(/Discussed in Grill · 1 outside/).click()
    await click('Revisit in Grill')
    await dialog.locator('.grill-answer').getByText(reply).waitFor()
    assert.deepEqual(state().focused, [])
  })
}

test('navigation stays local and reset clears unsent answers across questions while preserving sent ones', async t => {
  const questions = [first, second, { ...second, id: 'Q3', prompt: 'Tell the editor?' }]
  const { frame, click, page, state, call } = await open(t, { brief: title, design: { title, focus: 'Interview', questions } })
  const primary = frame.locator('.question-nav .primary')
  const field = frame.getByLabel('Your own answer')
  const received = call('next', 8)
  await page.locator('#chatInput').fill('Q1: yes')
  await page.locator('#chatInput').press('Enter')
  await received
  await frame.locator('.round-agenda button').first().click()
  await frame.locator('.pick[aria-pressed=true]').waitFor()
  const sent = state().draft
  assert.ok(sent.questions[0].picked)
  await click('Next question →')
  await field.fill('On weekdays')
  assert.equal(await primary.innerText(), 'Next question →')
  await click('Next question →')
  assert.equal(await primary.innerText(), 'Next round')
  await frame.getByText('Open questions carry forward.').waitFor()
  await field.fill('Only on Fridays')
  assert.equal(await primary.innerText(), 'Next round')
  await field.fill('')
  assert.equal(await frame.locator('.pick[aria-pressed=true]').count(), 0)
  assert.equal(await primary.innerText(), 'Next round')
  await click('← Back')
  assert.equal(await field.inputValue(), 'On weekdays')
  assert.equal(await frame.locator('.pager .reset-answers').count(), 0)
  await click('Reset all unsent answers')
  await frame.locator('.round-agenda button').nth(1).click()
  assert.equal(await field.inputValue(), '')
  await click('Next question →')
  assert.equal(await field.inputValue(), '')
  await frame.locator('.round-agenda button').first().click()
  assert.equal(await frame.locator('.pick[aria-pressed=true]').getAttribute('aria-label'), first.recommendation)
  assert.deepEqual(state().draft, sent)
})

test('discuss, answer across the agenda, revise and advance only on request', async (t) => {
  const questions = [first, second, ...['Share corrections?', 'Explain changes?', 'Notify teammates?']
    .map((prompt, i) => ({ ...second, id: 'Q' + (i + 3), prompt, recommendation: 'Ask me first' }))]
  const { frame, page, call, state } = await open(t, { brief: title, design: { title, focus: 'Interview', questions } })
  const send = async (message) => {
    const event = call('next', 8)
    await page.locator('#chatInput').fill(message)
    await page.locator('#chatInput').press('Enter')
    return event
  }
  const agenda = frame.getByRole('navigation', { name: 'This round' })
  const buttons = agenda.getByRole('button')
  const undo = agenda.getByRole('button', { name: /Q2.*Allow undo\?/ })
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 920 })
    await undo.waitFor()
    assert.deepEqual(await buttons.allInnerTexts(), questions.map(q => q.id))
    assert.equal(await buttons.evaluateAll(items => new Set(items.map(el => el.offsetTop)).size), 1)
  }
  await undo.click()
  await frame.locator('h2#Q2:focus').waitFor()
  assert.equal(await undo.getAttribute('aria-current'), 'step')
  const discussion = await send('What might go wrong if I do this?')
  await call('reply', { key: discussion.key, reply: 'A shared result could change.', changes: [] })
  assert.ok(!state().draft)
  await send('yes')
  await agenda.getByRole('button', { name: /Q2.*Yes, for a day/ }).waitFor()
  assert.equal((await undo.innerText()).replace(/\s/g, ''), 'Q2✓')
  assert.equal(state().draft.questions[1].picked, true)
  assert.equal(state().followUp, undefined)
  const batch = await send('Use the recommendations on 1, 3 and 5. For 4 only on weekends.')
  const answers = [1, 3, 5].map(i => ({
    id: 'Q' + i, option: questions[i - 1].recommendation, quote: 'Use the recommendations on 1, 3 and 5.',
  }))
  await assert.rejects(call('reply', { key: batch.key, answers: [{ id: 'Q4', quote: 'invented' }], reply: 'Done' }))
  await call('reply', { key: batch.key, answers: [...answers, { id: 'Q4', quote: 'only on weekends' }], reply: 'Still exploring.' })
  await agenda.getByRole('button', { name: /Q4.*only on weekends/ }).waitFor()
  await frame.getByRole('button', { name: 'Next round' }).waitFor()
  assert.equal(state().followUp, undefined)
  assert.equal(state().draft.questions.filter(q => q.picked).length, 5)
  await send('Q4: yes, instead just ask on Fridays')
  const pending = await call('status')
  await call('reply', { key: pending.key, answers: [{ id: 'Q4', quote: 'instead just ask on Fridays' }], reply: 'Updated.' })
  await agenda.getByRole('button', { name: /Q4.*instead just ask on Fridays/ }).waitFor()
  assert.equal(state().followUp, undefined)
  assert.equal(localChange(state().draft, 'yes', 'Q4').answer, 0)
  await frame.getByLabel('Your own answer').fill('Only for ten minutes')
  await frame.getByRole('button', { name: 'Edit brief', exact: true }).first().click()
  await send("Let's continue")
  assert.equal(state().draft.questions[1].other, 'Only for ten minutes')
  assert.equal(state().followUp.kind, 'manual')
  assert.equal(state().draft.questions[3].other, 'instead just ask on Fridays')
  assert.ok(state().base.questions.every(q => !q.picked))
})

test('the full endpoint, review and verification request survive the interview', () => {
  const endpoint = 'Review the class results with the teacher and preserve individual feedback. Do not publish student scores.'
  const summary = 'Record each agreed outcome. '.repeat(60) + endpoint
  const m = check({ title, questions: [{ ...first, picked: true }] })
  assert.equal(grounding.parse({ endpoint }).endpoint, endpoint)
  const { followUp } = continueInterview(m, { kind: 'review', summary })
  assert.equal(followUp.kind, 'review')
  assert.equal(followUp.summary, summary)
  assert.equal(continueInterview(m, { kind: 'check', subject: title, request: summary }).request, summary)
})

test('a partial conversation carries unanswered questions forward without inventing their answers', () => {
  const m = check({ title, questions: [{ ...first, picked: true }, second] })
  const input = interviewInput(m)
  assert.deepEqual(input.picks.map(item => item.id), ['Q1'])
  assert.deepEqual(input.open, [{ id: 'Q2', prompt: second.prompt }])
  const proposed = continueInterview(m, { kind: 'review', summary: 'All done' })
  assert.equal(proposed.followUp.kind, 'ask')
  assert.deepEqual(proposed.followUp.questions, ['Q2'])
  const next = continueInterview(m, { kind: 'ask', questions: [
    { prompt: 'Notify the original author?', recommendation: 'Yes', why: 'They can check the edit.' },
  ] })
  assert.deepEqual(next.followUp.questions, ['Q2', 'Q3'])
  assert.equal(next.followUp.question, 'Q2')
  assert.deepEqual(interviewInput(next.model).picks, input.picks)
})

test('diagram control policies cannot override the shared status with commentary', () => {
  const scene = {
    id: first.id, kind: 'machine', task: 'Try Retry from either surface.',
    nodes: [{ id: 'error', title: 'Failed' }, { id: 'ok', title: 'Saved' }],
    edges: [{ from: 'error', action: 'Retry', to: 'ok' }],
    paths: ['linked', 'read', 'separate'].map((controls, option) => ({ option, label: controls, controls })),
  }
  scene.paths[1].labels = ['Highlight only', 'Prototype unchanged']
  const result = illustrations({ title, questions: [first] }, { scenes: [scene] })
  for (const path of result.Q1.paths) assert.deepEqual(path.labels, ['Failed', 'Saved'])
  assert.deepEqual(result.Q1.paths.map(p => p.controls), ['linked', 'read', 'separate'])
})

test('the paired prototype and chart share semantic state across chat, policies, trace and Text', async t => {
  const { frame, page, call, state } = await open(t, { brief: title, design: { title, focus: 'Interview', questions: [first] } })
  const saved = state()
  const scene = {
    kind: 'machine', id: first.id, task: 'Follow a correction.',
    nodes: [{id:'local',title:'Draft'}, {id:'sent',title:'Shared',proposedBy:'Editor'},
      {id:'open',title:'No answer'}, {id:'confirmed',title:'Confirmed'}],
    edges: [{from:'local',action:'Send',to:'sent'}, {from:'local',action:'Clear',to:'open'},
      {from:'sent',action:'Confirm',to:'confirmed'}, {from:'open',action:'Edit',to:'local'}],
    paths: ['Proposed','Provisional','Open'].map((label,option) =>
      ({ option, label, labels:['Unsent',label,'Open','Agreed'] })),
  }
  for (const invalid of [
    { ...scene, edges: scene.edges.slice(0,2) },
    { ...scene, edges: [...scene.edges, {from:'sent',action:'Confirm',to:'local'}] },
    { ...scene, paths: scene.paths.map(p=>({...p,labels:p.labels.slice(1)})) },
  ]) assert.deepEqual(illustrations(saved.base,{scenes:[invalid]}),{})
  await call('illustrate',{key:saved.key,raw:{scenes:[scene]}})
  await page.reload()
  const stage = frame.getByRole('region',{name:'Interactive example'})
  const chart = stage.getByRole('region',{name:'State chart'})
  const proto = stage.getByRole('group',{name:'Prototype'})
  const press = (area,name) => area.getByRole('button',{name,exact:true}).click()
  const chat = async text => {
    const next = call('next',8)
    await page.locator('#chatInput').fill(text)
    await page.locator('#chatInput').press('Enter')
    await next
  }
  await chart.locator('svg').waitFor()
  await frame.getByLabel('Your own answer').fill('Only for the editor')
  await press(chart,'Send')
  await proto.getByText('Proposed',{exact:true}).waitFor()
  await press(stage,'Provisional')
  await chart.getByText('Current state · Provisional').waitFor()
  await proto.getByText('From · Editor').waitFor()
  await chat('Show me this as inline code')
  await stage.locator('code').waitFor()
  assert.match(await stage.locator('code').innerText(),/Provisional/)
  await press(stage,'Markdown')
  assert.match(await stage.locator('pre').innerText(),/Provisional/)
  await press(frame,'Text')
  await press(frame,'Visual')
  assert.match(await stage.locator('pre').innerText(),/Provisional/)
  await chat('Show me the state chart')
  await chart.getByText('Current state · Provisional').waitFor()
  assert.equal(await proto.count(), 0)
  await chat('Show me both')
  await press(proto,'Confirm')
  await chart.getByText('Current state · Agreed').waitFor()
  await press(stage,'Trace')
  assert.deepEqual(await stage.locator('li b').allTextContents(),['Starting point','Send','Confirm'])
  await press(stage,'Both')
  await press(stage,'Reset example')
  await press(stage,'Open')
  await press(proto,'Clear')
  await chart.getByText('Current state · Open').waitFor()
  assert.equal(await chart.getByRole('button',{name:'Confirm'}).count(),0)
  await press(chart,'Edit')
  await press(proto,'Send')
  await chart.getByText('Current state · Open').waitFor()
  await chart.getByRole('button',{name:'Confirm'}).waitFor()
  assert.equal(await frame.getByLabel('Your own answer').inputValue(),'Only for the editor')
  for (const k of ['base','draft','brief','key']) assert.deepEqual(state()[k], saved[k])
  assert.equal(state().rounds.length,3)
  assert.equal(state().pending,undefined)
})

test('generated examples handle dependencies, edits, notices, and isolated custom input', async t => {
  const questions = ['agenda','source','diff','notice','custom'].map((prompt,i) =>
    ({...first,id:'Q'+(i+1),prompt:prompt+'?'}))
  const design = {title,focus:'Interview',questions}
  const {page, frame, state, call} = await open(t,{brief:title,design})
  const saved = state()
  const paths = fn => first.options.map((label,option)=>({option,label,...fn(option)}))
  const raw = { scenes: [
    {id:'Q1',task:'Remove retry',kind:'agenda',event:'Remove Retry',
      items:[{title:'Retry style',status:'Open',affected:true},{title:'Close style',status:'Open',affected:false}],
      paths:paths(i=>({treatment:['explain','remove','keep'][i],reason:'No retry'}))},
    {id:'Q2',task:'Edit a line',kind:'source',source:'Brief wording',value:'First',other:'Second',target:'Next question',
      paths:paths(i=>({use:['source','other','hold'][i],template:'Use {value}?'}))},
    {id:'Q3',task:'Check edits',kind:'diff',edits:[{label:'Delay',before:'5',after:'2'},{label:'Label',before:'OK',after:'Save'}],
      paths:paths(i=>({decisions:['suggest',['suggest','apply','drop'][i]]}))},
    {id:'Q4',task:'Try twice',kind:'notice',action:'Replace',before:'Earlier',after:'Newer',
      paths:paths(i=>({mode:['once','block','none'][i],message:'Replace earlier choice?'}))},
    {id:'Q5',task:'Edit and try',kind:'custom',inputs:[{label:'Sample note',value:'Default'}],
      nodes:[{id:'draft',title:'Draft'},{id:'sent',title:'Sent',detail:'Note · {0}'}],
      edges:[{from:'draft',action:'Try send',to:'sent'}],paths:paths(i=>({labels:['Draft',first.options[i]]}))},
  ]}
  await call('illustrate',{key:saved.key,raw})
  await page.reload()
  const stage = frame.getByRole('region',{name:'Interactive example'})
  const go = async i => {
    await frame.locator('.round-agenda button').nth(i).click()
    await stage.getByText(raw.scenes[i].task,{exact:true}).waitFor()
  }
  const click = name => stage.getByRole('button',{name,exact:true}).first().click()
  await click('Remove Retry')
  await stage.getByText('Set aside').waitFor()
  await click(first.options[1])
  assert.doesNotMatch(await stage.innerText(),/Retry style/)
  await go(1)
  await stage.getByLabel('Brief wording').fill('Edited')
  await stage.getByText('Use Edited?').waitFor()
  await click(first.options[1])
  await stage.getByText('Use Second?').waitFor()
  await click('Match recorded answer')
  await stage.getByText('Sources match').waitFor()
  assert.equal(await stage.getByText('Use Second?').count(), 1)
  await click(first.options[2])
  await stage.getByLabel('Brief wording').fill('Unconfirmed')
  await stage.getByText('Mismatch · paused').waitFor()
  assert.doesNotMatch(await stage.innerText(), /Use Unconfirmed/)
  await click('Markdown')
  assert.match(await stage.locator('pre').innerText(), /Next question.*Paused/)
  await click('Preview')
  await stage.getByLabel('Brief wording').fill('Edited')
  await go(2)
  await click(first.options[1])
  await stage.getByLabel('Edit Label').fill('My draft')
  await click('Stop typing')
  assert.equal(await stage.getByText('Suggested',{exact:true}).count(),2)
  await click('Accept')
  await click('Decline')
  await stage.getByText('Applied',{exact:true}).waitFor()
  await stage.getByText('Declined',{exact:true}).waitFor()
  await click('Markdown')
  assert.match(await stage.locator('pre').innerText(),/My draft.+Declined/)
  await go(3)
  await click('Replace')
  await stage.getByRole('status').waitFor()
  await click('Replace')
  assert.equal(await stage.getByRole('status').count(),0)
  await click(first.options[1])
  await click('Cancel')
  await stage.getByText('Earlier',{exact:true}).waitFor()
  await go(4)
  await stage.getByLabel('Sample note').fill('Try a different note')
  await click('Try send')
  await stage.getByText('Note · Try a different note',{exact:true}).waitFor()
  await click('Plain text')
  assert.match(await stage.locator('pre').innerText(),/Try a different note/)
  await go(1)
  assert.equal(await stage.getByLabel('Brief wording').inputValue(),'Edited')
  for(const k of ['base','draft','brief','key','rounds'])assert.deepEqual(state()[k],saved[k])
})
