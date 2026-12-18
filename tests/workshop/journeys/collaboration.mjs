import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { test } from 'node:test'
import { chromium } from 'playwright'

const launcher = path.resolve(import.meta.dirname, '../../../skills/workshop/scripts/workshop.mjs')
const build = execFileSync(process.execPath, [launcher, 'prepare'], { encoding: 'utf8' }).trim()
const { run } = await import(build + '/session.mjs')
const { sections, locate, spliceSection } = await import(build + '/sections.mjs')
const { compareDraft, reconcileNotes } = await import(build + '/reconcile.mjs')
const { exchange } = await import(build + '/native-figma.mjs')
const url = 'https://www.figma.com/spec/abcdefghijklmnopqrstuvwxyz?node-id=7-1'
const title = '# Proof corrections\n\n'
const old = 'A corrected file may pause the run.'
const proposed = 'Hold the run if the correction is logged first. A hold reserves no slot.'
const original =
  'Private account history.\n\n## Print rule\n\n' + old + '\n\n## Delivery\n\nKeep the item code.'
const id = sections(original)[0].id
const link = {
  url,
  token: 'snapshot',
  checked: new Date().toISOString(),
  remote: { id: '7:1', markdown: title + proposed, header: title, body: proposed },
}
const choose = (draft, latest) => compareDraft({ baseBrief: original, brief: draft, section: id }, latest)

test('a section cannot change scope silently, including after a conflicting rename', () => {
  const mine = original.replace(old, proposed)
  const elsewhere = original.replace('Private', 'Confidential').replace('item', 'order')
  const edits = choose(mine, elsewhere)
  assert.equal(edits.apply(edits.merged), elsewhere.replace(old, proposed))
  assert.equal(choose(mine, original.replace(old, 'Different rule.')).merged, null)
  assert.equal(choose(mine, original.replace('Print rule', 'Revised')).missing, true)
  assert.equal(choose(mine, original + '\n\n## Print rule\n\nOther').missing, true)
  assert.throws(() => spliceSection(original, locate(original, id), '## New heading\n\nOther'), /boundaries/)
  assert.throws(() => spliceSection(original, locate(original, id), '~~~\ncode'), /boundaries/)
  const crlf = ('~~~\n## Example\n~~~\n\n' + original).replaceAll('\n', '\r\n')
  assert.equal(sections(crlf).length, 2)
  assert.equal(spliceSection(crlf, locate(crlf, id), proposed), crlf.replace(old, proposed))
  const note = { id: 'one', text: 'Capacity', disposition: 'Objection' }
  const merged = reconcileNotes({ notes: [{ ...note, text: 'Support' }], baseNotes: [note] }, [
    { ...note, text: 'Press' },
  ])
  assert.equal(merged.disputed, 1)
  assert.deepEqual(
    merged.notes.map((n) => n.text),
    ['Press', 'Support'],
  )
})

test('choosing an empty line and deleting the passage keep different source bytes', () => {
  const baseBrief = 'One\nTwo\nThree'
  const other = 'One\nChanged\nThree'
  for (const brief of ['One\n\nThree', 'One\nThree']) {
    const conflict = compareDraft({ baseBrief, brief }, other)
    assert.equal(conflict.merged, null)
    assert.equal(conflict.apply(conflict.mine), brief)
    assert.equal(conflict.apply(conflict.theirs), other)
  }
})

test('preview and write bind the same range and never share the surrounding text', async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'range-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const state = { base: { title: 'Press', questions: [{ id: 'Q1' }] }, brief: original, key: 'v1', n: 1 }
  fs.writeFileSync(dir + '/state.json', JSON.stringify(state))
  fs.writeFileSync(dir + '/native-spec.json', JSON.stringify(link))
  const connect = async () => ({
    close() {},
    async callTool() {
      return { structuredContent: { sessionId: 'test' } }
    },
    async workshop(key, session, program) {
      assert.doesNotMatch(JSON.stringify(program), /Private account|item code/)
      if (program.action === 'update') {
        assert.equal(program.change.newText, old)
        return { structuredContent: { workshop: { id: '7:1', markdown: title + old } } }
      }
      return { structuredContent: { workshop: link.remote } }
    },
  })
  const send = (action, token, section = id) =>
    exchange(dir, { action, token, section, key: state.key, question: 'Q1', kind: 'spec' }, connect)
  const { preview } = await send('preview', link.token)
  assert.equal(preview.body.change.newText, old)
  await assert.rejects(send('write', preview.id, ''), /expired/)
  const again = await send('preview', link.token)
  const updated = await send('write', again.preview.id)
  assert.equal(updated.link.sent, old)
  assert.equal(updated.link.section, id)
})

async function openPair(t, interview = false) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'collaboration-'))
  const dir = root + '/session'
  const input = JSON.parse(fs.readFileSync(import.meta.dirname + '/../press.json'))
  input.brief = original
  if (interview) input.design.focus = 'Interview'
  input.context.caller = { item: 'Disputed proof', playbook: 'Feature' }
  fs.writeFileSync(root + '/input.json', JSON.stringify(input))
  const session = (cmd, arg) => run(cmd, dir, arg)
  const info = await session('open', root + '/input.json')
  fs.writeFileSync(dir + '/native-spec.json', JSON.stringify(link))
  const read = (name) => fs.readFileSync(dir + '/' + name, 'utf8')
  const state = () => JSON.parse(read('state.json'))
  const browser = await chromium.launch({ executablePath: process.env.CHROME })
  t.after(async () => {
    await browser.close()
    await session('close')
    fs.rmSync(root, { recursive: true, force: true })
  })
  const errors = []
  async function editor() {
    const page = await browser.newPage({ viewport: { width: 1320, height: 920 } })
    page.setDefaultTimeout(7000)
    page.on('pageerror', (e) => errors.push(e.message))
    await page.goto(info.url)
    const frame = page.frameLocator('#artifact'),
      dlg = frame.locator('dialog[open]')
    const click = (name) => frame.getByRole('button', { name, exact: true }).first().click()
    const source = frame.getByLabel('Markdown source')
    const wait = (n) =>
      frame
        .locator('.brief-actions')
        .getByText('Draft v' + n)
        .waitFor()
    if (interview) await click('Edit brief')
    await frame.locator('.ProseMirror').waitFor()
    return { page, frame, dlg, click, source, wait }
  }
  const support = await editor(),
    press = await editor()
  const { click, dlg, frame, page } = support
  const snap = async (name) => {
    if (process.env.WORKSHOP_EVIDENCE) {
      await page.getByRole('button', { name: 'Show anyway' }).waitFor({ state: 'hidden' })
      await page.screenshot({ path: process.env.WORKSHOP_EVIDENCE + '/' + name + '.png' })
    }
  }
  const uploads = []
  page.on('request', (req) => {
    if (req.postData()) uploads.push(req.postData())
  })
  const storage = (tab, text) =>
    tab.waitForFunction((text) => {
      const entry = Object.entries(sessionStorage).find(([k]) => k.startsWith('workshop:unsaved:'))
      return text ? entry?.[1].includes(text) : !entry
    }, text)
  const away = async (text) => {
    await storage(page, text)
    await storage(press.page, null)
    await page.goto('about:blank')
  }
  const resume = async () => {
    await page.goto(info.url)
    await dlg.getByText(/Restored your/).waitFor()
    assert.deepEqual(errors, [])
  }
  return {
    support,
    press,
    click,
    dlg,
    frame,
    page,
    snap,
    dir,
    state,
    read,
    session,
    errors,
    input,
    uploads,
    storage,
    away,
    resume,
  }
}

test('two editors keep a scoped return, dissent and original caller through Alignment', async (t) => {
  const { support, press, click, dlg, frame, page, snap, dir, state, read, session, errors, input } =
    await openPair(t)
  await click('Figma exchange')
  await dlg.getByLabel('Compare with').selectOption({ label: 'Print rule' })
  await dlg.getByText(old).waitFor()
  assert.doesNotMatch(await dlg.innerText(), /Private account|item code/)
  const sentence = dlg.locator('.incoming .clause').last()
  await sentence.focus()
  await page.keyboard.press('ArrowUp')
  await page.keyboard.press('Enter')
  await click('Grill sentence')
  const topic = await dlg.getByLabel('What should we look at more closely?').inputValue()
  assert.equal(topic, 'Hold the run if the correction is logged first.')
  await click('Back without recording')
  await dlg.getByRole('button', { name: 'Grill sentence' }).waitFor()
  await snap('scoped')
  await click('Clear')
  await click('Review in brief →')
  await dlg.getByText(/Only “Print rule” changes/).waitFor()
  await press.click('Markdown')
  const latest = original.replace('item code', 'updated order code')
  await press.source.fill(latest)
  await press.click('Save draft')
  await press.wait(2)
  await click('Combine separate edits')
  const changed = {
    ...link,
    token: 'rechecked',
    remote: {
      ...link.remote,
      body: 'Allow a five minute hold.',
      markdown: title + 'Allow a five minute hold.',
    },
  }
  fs.writeFileSync(dir + '/native-spec.json', JSON.stringify(changed))
  await dlg.getByRole('button', { name: 'Save draft' }).click()
  await click('Compare latest Spec')
  await dlg.getByText('Allow a five minute hold.').waitFor()
  await snap('stale-return')
  await click('Keep mine')
  await dlg.getByRole('button', { name: 'Save draft' }).click()
  await support.wait(3)
  await press.wait(3)
  assert.equal(state().brief, latest.replace(old, proposed))
  assert.equal(state().rounds.at(-1).sourceSection, 'Print rule')
  await page.reload()
  await click('Figma exchange')
  await dlg.getByLabel('Compare with').waitFor()
  assert.equal(await dlg.getByLabel('Compare with').inputValue(), id)
  await dlg.getByRole('button', { name: 'Close' }).click()
  await click('Markdown')
  await support.source.fill(state().brief.replace('no slot', 'no capacity'))
  await press.source.fill(state().brief.replace('no slot', 'no press time'))
  await press.click('Save draft')
  await press.wait(4)
  await click('Review changes')
  await dlg.getByLabel('Resolved wording').waitFor()
  await snap('same-passage')
  const resolved = state().brief.replace('no press time', 'no slot or press time')
  assert.doesNotMatch(await dlg.innerText(), /Private account|order code/)
  await click('Use mine')
  assert.match(await dlg.getByLabel('Resolved wording').inputValue(), /no capacity/)
  await dlg.getByLabel('Resolved wording').fill(proposed.replace('no slot', 'no slot or press time'))
  await click('Review resolved wording')
  await dlg.getByRole('button', { name: 'Save draft' }).click()
  await support.wait(5)
  assert.equal(state().brief, resolved)
  assert.equal(state().rounds.at(-1).alternatives.length, 2)
  assert.equal(state().notes[0].disposition, 'Objection')
  await click('Final brief ↗')
  await click('Return to Poteto mode')
  await dlg.getByText(/Ready for Poteto mode/).waitFor()
  const event = await session('watch', 1)
  assert.equal(event.event, 'alignment')
  assert.equal(event.caller.playbook, 'Feature')
  const packet = read('poteto.md')
  for (const sentence of [topic, 'updated order code', input.notes[0].text, 'Print rule · <' + url + '>'])
    assert.ok(packet.includes(sentence), sentence)
  assert.doesNotMatch(packet, /no capacity|no press time/)
  assert.deepEqual(errors, [])
})

test('return to a half-written resolution without extending it over a later Delivery edit', async (t) => {
  const { support, press, click, dlg, frame, page, snap, state, uploads, storage, away, resume } =
    await openPair(t, true)
  await click('Markdown')
  const mine = 'On a hold, the buyer loses the slot.'
  await support.source.fill(original.replace(old, mine))
  await press.click('Markdown')
  const theirs = 'A hold reserves nothing.'
  const second = original.replace(old, theirs)
  await press.source.fill(second)
  await press.click('Save draft')
  await press.wait(2)
  await click('Review changes')
  const answer = dlg.getByLabel('Resolved wording')
  const rule = 'A hold reserves nothing but we call the buyer before a new claim.'
  await answer.fill(rule)
  await away(rule)
  const third = second.replace('item code', 'order code')
  await press.source.fill(third)
  await press.click('Save draft')
  await press.wait(3)
  await resume()
  assert.equal(await answer.inputValue(), rule)
  assert.doesNotMatch(await dlg.innerText(), /Delivery|Private account|Use latest/)
  assert.ok(await frame.getByRole('button', { name: 'Save draft' }).isDisabled())
  await snap('restored-resolution')
  await answer.fill(rule.replace('we', 'Support will'))
  await click('Compare with v3')
  await click('Combine separate edits')
  assert.equal(state().brief, third)
  assert.ok(!uploads.join('').includes('call the buyer'))
  await dlg.getByRole('button', { name: 'Save draft' }).click()
  await support.wait(4)
  await storage(page, null)
  assert.equal(state().brief, third.replace(theirs, rule.replace('we', 'Support will')))
  assert.deepEqual(state().rounds.at(-1).alternatives, [mine, theirs])
  await page.reload()
  await frame.getByRole('button', { name: 'Edit brief' }).first().waitFor()
  assert.equal(await dlg.count(), 0)
})

test('an interrupted Grill keeps the sentence and private text through changes and returns an open question', async (t) => {
  const {
    support,
    press,
    click,
    dlg,
    frame,
    page,
    snap,
    state,
    session,
    input,
    read,
    uploads,
    storage,
    away,
    resume,
  } = await openPair(t)
  await click('Figma exchange')
  await dlg.getByLabel('Compare with').selectOption({ label: 'Print rule' })
  await dlg.getByText(old).waitFor()
  const clause = dlg.locator('.incoming .clause').last()
  await clause.click()
  const topic = (await clause.innerText()).trim()
  await click('Grill sentence')
  const question = 'Who calls the buyer if the hold expires?'
  const prompt = 'Check for a holiday closure.'
  await dlg.getByLabel('Follow-up for this grill').fill(prompt)
  await click('Record outcome →')
  await click('Open question')
  const answer = dlg.getByLabel('What is still unresolved?')
  await answer.fill(question)
  await away(question)
  await press.click('Markdown')
  const revised = original.replace(old, 'Expire the hold after three minutes.')
  await press.source.fill(revised)
  await press.click('Save draft')
  await press.wait(2)
  await resume()
  assert.equal(await answer.inputValue(), question)
  assert.equal(await dlg.getByLabel('What should we look at more closely?').inputValue(), topic)
  const record = dlg.getByRole('button', { name: 'Record in brief' })
  assert.ok(await record.isDisabled())
  assert.match(await dlg.innerText(), /Expire the hold/)
  await snap('restored-grill')
  await page.keyboard.press('Escape')
  await dlg.getByLabel('Compare with').waitFor()
  assert.equal(await dlg.getByLabel('Compare with').inputValue(), id)
  await dlg.getByRole('button', { name: 'Close' }).click()
  await click('Final brief ↗')
  assert.ok(await dlg.getByRole('button', { name: 'Return to Poteto mode' }).isDisabled())
  await click('Resume grill · Q1')
  assert.ok(await record.isDisabled())
  await click('← Back to discussion')
  assert.equal(await dlg.getByLabel('Follow-up for this grill').inputValue(), prompt)
  await click('Record outcome →')
  await click('Continue with v2')
  assert.ok(await record.isEnabled())
  assert.ok(!uploads.join('').includes(question))
  assert.equal(state().n, 2)
  assert.ok(!read('brief.md').includes(question))
  await record.click()
  await support.wait(3)
  await storage(page, null)
  await dlg.getByLabel('Compare with').waitFor()
  assert.equal(state().focused.length, 1)
  assert.equal(state().focused[0].open, true)
  assert.equal(state().focused[0].topic, topic)
  await dlg.getByRole('button', { name: 'Close' }).click()
  await click('Decision history')
  await dlg.getByText(topic + ' · ' + question, { exact: true }).waitFor()
  await dlg.getByRole('button', { name: 'Close' }).click()
  await click('Final brief ↗')
  await click('Return to Poteto mode')
  await dlg.getByText(/Ready for Poteto mode/).waitFor()
  const event = await session('watch', 1)
  assert.equal(event.event, 'alignment')
  assert.equal(event.caller.playbook, 'Feature')
  for (const item of [topic, question, url, input.notes[0].text, revised])
    assert.ok(read('poteto.md').includes(item), item)
  assert.ok(!uploads.join('').includes(prompt))
  assert.ok(!read('poteto.md').includes(prompt))
})

test('discard, a different workspace and storage failure never offer a stale draft', async (t) => {
  const { support, click, dlg, page, state, storage, errors } = await openPair(t)
  const trial = 'An unfinished change to the booking rule.'
  const write = async () => {
    await click('Markdown')
    await support.source.fill(trial)
    await storage(page, trial)
  }
  await write()
  const entry = await page.evaluate(() =>
    Object.entries(sessionStorage).find(([key]) => key.startsWith('workshop:unsaved:')),
  )
  const [key, raw] = entry
  const snapshot = JSON.parse(raw)
  await page.reload()
  await dlg.getByText(trial).waitFor()
  await click('Discard local edits')
  await storage(page, null)
  for (const variant of [
    { ...snapshot, workspace: crypto.randomUUID() },
    { ...snapshot, at: 0 },
    { ...snapshot, draft: {} },
  ]) {
    await page.evaluate(([key, value]) => sessionStorage.setItem(key, JSON.stringify(value)), [key, variant])
    await page.reload()
    await support.wait(1)
    await storage(page, null)
    assert.equal(await dlg.count(), 0)
  }
  await write()
  await page.evaluate(() => {
    const save = Storage.prototype.setItem
    Storage.prototype.setItem = function (key, value) {
      if (key.startsWith('workshop:unsaved:')) throw new DOMException('No space', 'QuotaExceededError')
      return save.call(this, key, value)
    }
  })
  await support.source.fill('Do not share this change.')
  await support.frame.getByText(/This tab can’t keep/).waitFor()
  await storage(page, null)
  assert.equal(await support.source.inputValue(), 'Do not share this change.')
  assert.equal(state().brief, original)
  assert.deepEqual(errors, [])
})

test('editing the underlying draft keeps a prior resolution separate from the new range', async (t) => {
  const { support, press, click, dlg, page, storage, state } = await openPair(t)
  await click('Markdown')
  const own = original.replace(old, 'Keep the slot.')
  await support.source.fill(own)
  await press.click('Markdown')
  await press.source.fill(original.replace(old, 'Release the slot.'))
  await press.click('Save draft')
  await press.wait(2)
  await click('Review changes')
  const answer = dlg.getByLabel('Resolved wording')
  const partial = 'Offer the buyer a later slot.'
  await answer.fill(partial)
  await page.keyboard.press('Escape')
  await support.source.fill(own.replace('item code', 'tracking number'))
  await storage(page, 'tracking number')
  await page.reload()
  await dlg.getByText(partial).waitFor()
  assert.equal(await answer.inputValue(), '')
  assert.ok(await dlg.getByRole('button', { name: 'Review resolved wording' }).isDisabled())
  assert.ok(!state().brief.includes('tracking number'))
  await click('Discard local edits')
  await storage(page, null)
})
