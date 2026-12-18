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
const { requests, illustrations, illustrationTarget } = await import(build + '/illustrations.mjs')
const { listenerActive } = await import(build + '/responder.mjs')
const { run } = await import(build + '/session.mjs')
const { check, apply, localChange } = await import(build + '/patches.mjs')
const { continueInterview, interviewInput } = await import(build + '/grilling.mjs')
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
  assert.equal(interviewInput(next).picks[1].other, 'Only before publication')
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
  assert.deepEqual(requests(m).map(q => q.id), ['Q1'])
  const before = JSON.stringify(m)
  const screens = first.options.map((_, option) => ({
    option, status: 'Preview ' + option, message: 'Review this correction.',
    actions: [{ label: 'Cancel', result: 'Correction discarded.', changedResult: 'Nothing sent.' }],
  }))
  const scene = { id: first.id, request: 'Correct a match', screens }
  const saved = illustrations(m, { scenes: [scene] })
  assert.equal(saved.Q1.screens.length, first.options.length)
  assert.deepEqual(requests(m, saved), [])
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
  await frame.getByRole('button', { name: 'If offline?' }).click()
  assert.equal(await frame.getByText('Saved data unavailable.').count(), first.options.length)
  await frame.getByRole('button', { name: 'Cancel', exact: true }).first().click()
  await frame.getByText('Nothing sent.').waitFor()
  assert.equal(await frame.locator('.pick[aria-pressed=true]').count(), 0)
  assert.deepEqual(await frame.locator('.answer .pick').allTextContents(), [...first.options, ' Other'])
  assert.deepEqual(state().base, original.base)
  assert.equal(state().key, original.key)
  assert.equal(state().rounds.length, 0)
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
  await click('Other')
  const answer = 'Yes, except for shared work'
  await frame.getByLabel('Your own answer').fill(answer)
  await click('Text')
  await frame.getByLabel('Q1 your own answer').waitFor()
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
    assert.equal(await other.locator('textarea').count(), 0)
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
    const { page, frame, click, call, state } = await open(t, { brief: 'Edit', design })
    const dialog = frame.locator('dialog[open]')
    await page.setViewportSize({ width: 1440, height: 960 })
    if (target === 'S1') await click('Library')
    await click('Grill selection')
    const received = page.waitForResponse((r) => r.url().endsWith('/prompts') && r.request().method() === 'POST')
    await click('Ask for an example')
    assert.ok((await received).ok())
    const { key, pending } = await call('next', 8)
    assert.equal(pending[0].prompt.split('\n')[0], 'Focused grill · ' + target)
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
