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

test('two editors keep a scoped return, dissent and original caller through Alignment', async (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'collaboration-'))
  const dir = root + '/session'
  const input = JSON.parse(fs.readFileSync(import.meta.dirname + '/../press.json'))
  input.brief = original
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
    await frame.locator('.ProseMirror').waitFor()
    return { page, frame, dlg, click, source, wait }
  }
  const support = await editor(),
    press = await editor()
  const { click, dlg, frame, page } = support
  const snap = async (name) => {
    if (process.env.WORKSHOP_EVIDENCE)
      await page.screenshot({ path: process.env.WORKSHOP_EVIDENCE + '/' + name + '.png' })
  }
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
