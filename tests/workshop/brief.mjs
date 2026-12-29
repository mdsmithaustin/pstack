import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import { chromium } from 'playwright'

const tool = path.resolve(import.meta.dirname, '../../skills/workshop/scripts/workshop.mjs')
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'brief-'))
const dir = temp + '/session'
const launch = (...args) => JSON.parse(execFileSync(process.execPath, [tool, ...args], { encoding: 'utf8' }))
const run = (cmd, ...args) => launch(cmd, dir, ...args)
const read = (file) => fs.readFileSync(dir + '/' + file, 'utf8')
const state = () => JSON.parse(read('state.json'))
const input = JSON.parse(fs.readFileSync(import.meta.dirname + '/press.json'))
const file = temp + '/response.json'
const browser = await chromium.launch({ executablePath: process.env.CHROME })
try {
  const info = run('open', import.meta.dirname + '/press.json')
  const p = await browser.newPage({ viewport: { width: 1410, height: 920 } })
  const errors = []
  p.on('pageerror', (e) => errors.push(e.message))
  p.setDefaultTimeout(8500)
  const f = p.frameLocator('#artifact')
  const button = (name) => f.getByRole('button', { name, exact: true }).first()
  const click = (name) => button(name).click()
  const dlg = f.locator('dialog[open]')
  const close = () => dlg.getByRole('button', { name: 'Close' }).click()
  await p.goto(info.url)
  await f.locator('.ProseMirror').waitFor()
  assert.match(read('brief.md'), /Open questions/)
  assert.doesNotMatch(read('brief.md'), /Answers kept/)
  await f.locator('.ProseMirror p').first().selectText()
  await click('+ Pin note')
  await dlg.getByLabel('Sticky note').fill('Does a correction cost the slot?')
  await dlg.getByLabel('Kind of note').selectOption('Question')
  await click('Add sticky · Q1')
  await dlg.getByRole('button', { name: 'Save draft' }).click()
  await dlg.locator('.modal-head button.primary').waitFor({ state: 'hidden' })
  assert.equal(state().notes.length, 3)
  assert.match(state().notes[2].quote, /buyer/)
  await close()
  await p.reload()
  await click('Sticky notes · 3')
  await close()
  await click('Figma exchange')
  const mockBoard = 'https://www.figma.com/board/abcdefghijklmnopqrstuvwxyz'
  const link = dlg.locator('.native input[type=url]')
  await link.fill('https://not-figma.example/board/abcdefghijklmnopqrstuvwxyz')
  await click('Read existing Spec')
  await dlg.getByRole('alert').filter({ hasText: 'Paste an HTTPS' }).waitFor()
  await link.fill(mockBoard)
  await click('Preview new Spec')
  await dlg.getByText('Publish to Figma', { exact: true }).waitFor()
  p.once('dialog', (d) => d.dismiss())
  await click('Publish to Figma')
  await dlg.getByText(/Publishing cancelled/).waitFor()
  assert.equal(fs.existsSync(dir + '/native-spec.json'), false)
  const denied = await p.request.post(info.url.replace('/session/', '/api/') + '/figma', {
    headers: { Origin: 'https://not-figma.example' },
    data: { action: 'status', kind: 'spec', question: 'Q1' },
  })
  assert.equal(denied.status(), 403)
  await dlg.getByText('Files and clipboard').click()
  const shared = await dlg.getByLabel('Outgoing text').inputValue()
  await dlg.getByLabel('Original shared Markdown')
    .setInputFiles({ name: 'shared.md', mimeType: 'text/markdown', buffer: Buffer.from(shared) })
  const returnedBox = dlg.getByLabel('Returned Markdown')
  const wording = 'Student reconnect rules. '.repeat(2200) + 'Except when scores are final.'
  await returnedBox.focus()
  await p.keyboard.insertText(wording)
  assert.equal(await returnedBox.inputValue(), wording)
  const stage = dlg.getByText('Stage returned wording')
  assert.ok(await stage.isEnabled())
  await returnedBox.fill('x'.repeat(250001))
  assert.ok(await stage.isDisabled())
  await dlg.getByRole('alert').filter({ hasText: 'Remove 1 more character' }).waitFor()
  await dlg
    .getByLabel('Original shared Markdown')
    .setInputFiles({ name: 'shared.md', mimeType: 'text/markdown', buffer: Buffer.from('older draft') })
  await dlg.getByLabel('Returned Markdown').fill('Concurrent change')
  await dlg.getByText(/Both versions changed/).waitFor()
  assert.equal(await dlg.getByText('Stage returned wording').count(), 0)
  await click('FigJam')
  const text = await dlg.getByLabel('Outgoing text').inputValue()
  const line = text.split('\n')[0] + ' Another idea'
  await dlg.getByLabel('Returned sticky notes').fill(line + '\n' + line + '\nNo tag')
  assert.equal(await dlg.getByText('Add as separate idea').count(), 2)
  await click('Add as separate idea')
  await dlg.getByRole('button', { name: 'Save draft' }).click()
  await dlg.locator('.modal-head button.primary').waitFor({ state: 'hidden' })
  await close()
  assert.equal(state().notes.length, 4)
  assert.equal(state().notes.at(-1).source, 'FigJam')
  const res = await p.request.post(info.url.replace('/session/', '/api/') + '/brief', {
    headers: { Origin: new URL(info.url).origin },
    data: { action: 'save', key: info.key, brief: 'Overwrite', notes: [] },
  })
  assert.equal(res.status(), 409)
  assert.equal(state().brief, input.brief)
  await click('Ask agent')
  await dlg.getByLabel('Message to the agent').fill('Suggest more precise wording.')
  await click('Send to agent')
  await p.locator('.bubble.user').first().waitFor()
  const request = run('next', '8')
  assert.match(request.pending[0].prompt, /more precise/)
  const edit = {
    question: 'Q1',
    before: 'Support wants to save the run.',
    after: 'Support logs corrections against the exact file.',
    reason: 'A replacement resets approval.',
  }
  const response = { key: request.key, briefEdit: edit, reply: 'Review the new wording. '.repeat(45), changes: [] }
  fs.writeFileSync(file, JSON.stringify(response))
  run('reply', file)
  assert.equal(state().brief, input.brief)
  assert.match(read('proposal.md'), /exact file/)
  await click('Review proposal')
  await click('Reject proposal')
  await f.locator('.brief-actions').getByText('Draft v1').waitFor()
  assert.equal(state().brief, input.brief)
  fs.writeFileSync(file, JSON.stringify({ ...response, key: state().key }))
  run('revise', file)
  await click('Review proposal')
  await click('Keep in draft')
  await f.locator('.brief-actions').getByText('Draft v2').waitFor()
  assert.match(read('brief.md'), /exact file/)
  assert.match(read('brief.md'), /Unconfirmed wording/)
  await click('Compare outcomes →')
  await f.locator('#Q1').waitFor()
  const ribbon = f.locator('.guided .ribbon')
  assert.equal(
    await ribbon
      .locator('.different')
      .first()
      .evaluate((e) => getComputedStyle(e).backgroundColor),
    'rgb(166, 195, 255)',
  )
  assert.match(
    await ribbon
      .locator('.tied')
      .first()
      .evaluate((e) => getComputedStyle(e).backgroundImage),
    /repeating-linear-gradient/,
  )
  const slider = f.getByRole('slider', { name: 'Support logs B' })
  await slider.press('End')
  assert.match(await f.locator('.outcomes').innerText(), /Decline B/)
  assert.equal(await f.locator('.pick[aria-pressed=true]').count(), 0)
  await slider.press('Home')
  await click('Hold if logged before claim')
  await click('Review answers →')
  await f.locator('.pin-control input').check()
  await f.locator('.answer-reason textarea').fill('Avoid wasting 800 posters.')
  await click('Send answers')
  await p.waitForTimeout(180)
  const proposed = run('next', '8')
  assert.equal(proposed.proposal, true)
  await click('Review proposal')
  await click('Keep in draft')
  await f.locator('.brief-actions').getByText('Draft v3').waitFor()
  assert.match(read('brief.md'), /Avoid wasting 800/)
  assert.match(read('brief.md'), /Working choice · Hold if logged before claim/)
  assert.match(read('brief.md'), /An objection remains open on Q1/)
  assert.doesNotMatch(read('brief.md'), /Unconfirmed wording/)
  assert.match(read('brief.md'), /Denied · stays at Hold/)
  assert.match(read('brief.md'), /Printing B · Print 800 of B/)
  assert.match(read('brief.md'), /Objection · Q1 · If the buyer never approves B/)
  assert.equal(read('brief.md').match(/Matches · Q1/g).length, 2)
  await click('← Back to writing')
  await click('Final brief ↗')
  assert.equal(await dlg.locator('pre').textContent(), read('brief.md'))
  await close()
  run('export', temp + '/portable')
  assert.equal(fs.readFileSync(temp + '/portable/brief.md', 'utf8'), read('brief.md'))
  await click('Compare outcomes →')
  await click('Try a tie at 14:02:20')
  await click('Swap log order')
  await click('Review answers →')
  await click('Propose new checks')
  await p.waitForTimeout(200)
  assert.equal(run('next', '8').proposal, true)
  assert.equal(read('brief.md').match(/Matches · Q1/g).length, 2)
  await click('Review proposal')
  await click('Keep in draft')
  await f.locator('.brief-actions').getByText('Draft v4').waitFor()
  assert.equal(read('brief.md').match(/Matches · Q1/g).length, 4)
  assert.match(read('brief.md'), /Claim 41 → correction 42. Decline B/)
  assert.match(read('brief.md'), /Correction 41 → claim 42. Hold/)
  assert.match(read('brief.md'), /Avoid wasting 800/)
  await click('← Back to writing')
  await click('Compare outcomes →')
  await click('Review answers →')
  await f.getByText('Review your answers').first().waitFor()
  assert.equal(await button('Propose new checks').count(), 0)
  await click('← Back')
  await click('Lock at approval')
  await click('Review answers →')
  await click('Send answers')
  await p.waitForTimeout(200)
  assert.equal(run('next', '8').proposal, true)
  await click('Review proposal')
  await click('Keep in draft')
  await f.getByText(/Reconcile before handoff/).waitFor()
  assert.match(read('brief.md'), /Review required/)
  assert.throws(() => launch('export', dir, temp + '/bad-export'), /conflicting brief/)
  await click('← Back to writing')
  await click('Markdown')
  const source = f.getByLabel('Markdown source')
  await source.fill((await source.inputValue()) + '\n\nThe press can work offline.')
  await click('Save draft')
  await f.locator('.brief-actions').getByText('Draft v6').waitFor()
  assert.equal(state().base.questions[0].picked, undefined)
  assert.match(read('brief.md'), /Needs review/)
  assert.doesNotMatch(read('brief.md'), /Answers kept/)
  for (const width of [390, 580, 975, 1280]) {
    await p.setViewportSize({ width, height: 860 })
    await p.waitForTimeout(120)
    assert.ok(
      await f.locator('body').evaluate((el) => el.scrollWidth <= innerWidth + 1),
      'Overflow at ' + width,
    )
  }
  const testURL = mockBoard + '?node-id=5-1'
  const local = state().brief
  const returned = local.replace('The press can work offline.', 'Confirm the file before going offline.')
  fs.writeFileSync(
    dir + '/native-spec.json',
    JSON.stringify({
      url: testURL,
      token: 'remote',
      checked: new Date().toISOString(),
      sent: local,
      base: { body: local },
      remote: { id: '5:1', body: returned, header: '# Proof' },
    }),
  )
  await click('Figma exchange')
  await dlg.getByText('Proposed in Figma').waitFor()
  await dlg.locator('.incoming .clause').first().click()
  assert.equal(await dlg.getByRole('button', { name: 'Review in brief →' }).count(), 0)
  await click('Clear')
  await click('Full text')
  await click('Changes')
  await click('Edit wording')
  await click('Cancel edit')
  await click('Review in brief →')
  assert.equal(state().brief, local)
  await dlg.getByRole('button', { name: 'Save draft' }).click()
  await f.locator('.brief-actions').getByText('Draft v7').waitFor()
  assert.equal(state().brief, returned)
  assert.equal(state().rounds.at(-1).via, testURL)
  assert.ok(read('brief.md').includes(testURL))
  const sticky = 'Which clock determines the deadline?'
  fs.writeFileSync(
    dir + '/native-jam-Q1.json',
    JSON.stringify({
      url: mockBoard + '?node-id=6-1',
      token: 'cards',
      checked: new Date().toISOString(),
      remote: { id: '6:1', cards: [{ id: '6:2', text: sticky }] },
    }),
  )
  await click('Figma exchange')
  await click('FigJam · Gather ideas')
  await dlg.getByText(sticky).waitFor()
  await click('Grill this')
  assert.equal(await dlg.getByLabel('What should we look at more closely?').inputValue(), sticky)
  await dlg.getByLabel('Follow-up for this grill').fill('Challenge only the deadline.')
  assert.equal(await dlg.getByLabel('What should happen?').count(), 0)
  await click('Send to agent')
  await p.waitForTimeout(180)
  const scoped = run('next', '8')
  assert.match(scoped.pending[0].prompt, /^Focused grill · Q1/)
  const reply = 'What if support is offline?'
  fs.writeFileSync(file, JSON.stringify({ key: scoped.key, reply, changes: [] }))
  run('reply', file)
  await dlg.locator('.grill-answer').getByText(reply).waitFor()
  await click('Back without recording')
  await close()
  await click('Final brief ↗')
  await dlg.getByText(/Discussed in Grill · 1 outside/).click()
  assert.ok(!read('brief.md').includes(reply))
  await click('Revisit in Grill')
  await dlg.locator('.grill-answer').getByText(reply).waitFor()
  await click('Record outcome →')
  assert.equal(await dlg.getByLabel('What is still unresolved?').inputValue(), '')
  await click('← Back to discussion')
  await click('Back without recording')
  await close()
  await click('Figma exchange')
  await click('FigJam · Gather ideas')
  await dlg.getByText(sticky).waitFor()
  await click('Grill this')
  await click('Record outcome →')
  await dlg.getByLabel('What should happen?').fill('Use the receipt time at the press.')
  await click('← Back to discussion')
  await dlg.locator('.grill-answer').getByText(reply).waitFor()
  await click('Record outcome →')
  assert.equal(await dlg.getByLabel('What should happen?').inputValue(), 'Use the receipt time at the press.')
  await dlg.getByLabel('Why this choice?').fill('Only the press can confirm the hold.')
  await dlg.getByLabel('Example and expected result').fill('Offline at 14:02:10 means no promise.')
  await click('Record in brief')
  await f.locator('.brief-actions').getByText('Draft v8').waitFor()
  await dlg.getByText(sticky).waitFor()
  await close()
  assert.ok(read('brief.md').includes(mockBoard + '?node-id=6-2'))
  assert.match(read('brief.md'), /Follow-up to Q1 · Recorded in v8/)
  assert.match(read('brief.md'), /Use the receipt time at the press/)
  assert.equal(state().base.questions[0].picked, undefined)
  await click('Final brief ↗')
  assert.equal(await dlg.getByText(/Discussed in Grill/).count(), 0)
  await click('Return to Poteto mode')
  await dlg.getByText(/Ready for Poteto mode/).waitFor()
  assert.equal(run('watch', '1').event, 'alignment')
  assert.ok(read('poteto.md').endsWith(read('brief.md')))
  await close()
  await source.fill((await source.inputValue()) + '\n\nThe receipt clock has changed.')
  await click('Save draft')
  await f.locator('.brief-actions').getByText('Draft v9').waitFor()
  assert.equal(fs.existsSync(dir + '/poteto.md'), false)
  await f.getByText('Q1 · Needs review', { exact: true }).first().waitFor()
  const latest = state().brief
  const short = {
    url: mockBoard.replace('/board/', '/spec/') + '?node-id=7-1',
    token: 'standalone',
    checked: new Date().toISOString(),
    remote: { id: '7:1', header: '# Proof', body: 'Keep the slot.' },
    recovery: '# Proof\n\nPrevious rule.',
  }
  const preview = {
    id: 'test',
    url: short.url,
    direct: true,
    version: 9,
    body: { change: { oldText: short.remote.body, newText: latest, entire: true } },
  }
  const calls = []
  await p.route('**/api/*/figma', (route) => {
    const { action, kind } = route.request().postDataJSON()
    if (kind !== 'spec') return route.continue()
    calls.push(action)
    return route.fulfill({ json: { link: short, preview: action === 'preview' ? preview : null } })
  })
  await click('Figma exchange')
  await click('Figma Spec · Review wording')
  await click('Send to Figma')
  const download = p.waitForEvent('download')
  await click('Download Spec before last update attempt')
  assert.equal(fs.readFileSync(await (await download).path(), 'utf8'), short.recovery)
  await click('Preview update to this Spec')
  await dlg.getByRole('heading', { name: 'Replace the entire body of “Proof”' }).waitFor()
  assert.ok(await dlg.locator('.native-review h3').evaluate((el) => el === document.activeElement))
  assert.equal(await dlg.locator('del').textContent(), short.remote.body)
  p.once('dialog', (d) => d.dismiss())
  await click('Replace entire Spec body')
  await dlg.getByText(/Publishing cancelled/).waitFor()
  assert.ok(!calls.includes('write'))
  await click('Review in brief →')
  await dlg.getByText(/replaces the entire brief/).waitFor()
  await dlg.getByRole('button', { name: 'Replace entire brief' }).waitFor()
  await click('Discard local edits')
  assert.equal(state().brief, latest)
  assert.deepEqual(errors, [])
  console.log(
    'Brief, notes, Figma text review, agent edits, replay, final Markdown, stale saves and reopening passed.',
  )
} finally {
  await browser.close()
  if (fs.existsSync(dir + '/state.json')) run('close')
  fs.rmSync(temp, { recursive: true, force: true })
}
