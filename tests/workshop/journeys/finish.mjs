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
const question = 'Who calls the buyer?'
const objection = 'Do not release the press without a callback.'
const answer = 'Hold if logged before claim'

async function rehearsal(t, passage) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'finish-'))
  const dir = root + '/session'
  const input = JSON.parse(fs.readFileSync(import.meta.dirname + '/../press.json'))
  if (passage)
    input.wording = [
      {
        question: 'Q1',
        passage,
        revision: 1,
        prompt: input.design.questions[0].prompt,
        basis: 'Lock at approval',
      },
    ]
  input.context.caller = { item: 'Disputed proof', playbook: 'Feature' }
  fs.writeFileSync(root + '/input.json', JSON.stringify(input))
  const session = (cmd, arg) => run(cmd, dir, arg)
  const info = await session('open', root + '/input.json')
  const read = (name) => fs.readFileSync(dir + '/' + name, 'utf8')
  const state = () => JSON.parse(read('state.json'))
  const browser = await chromium.launch({ executablePath: process.env.CHROME })
  t.after(async () => {
    await browser.close()
    await session('close')
    fs.rmSync(root, { recursive: true, force: true })
  })
  const errors = []
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } })
  page.setDefaultTimeout(7000)
  page.on('pageerror', (e) => errors.push(e.message))
  await page.goto(info.url)
  const frame = page.frameLocator('#artifact'),
    dlg = frame.locator('dialog[open]')
  const click = (name) => frame.getByRole('button', { name, exact: true }).first().click()
  await frame.locator('.ProseMirror').waitFor()
  const action = (name) => dlg.getByRole('button', { name, exact: true })
  const uploads = []
  page.on('request', (r) => {
    if (r.url().endsWith('/brief') && r.postData()) uploads.push(r.postDataJSON())
  })
  const snap = async (name) => {
    if (process.env.WORKSHOP_EVIDENCE)
      await page.screenshot({ path: process.env.WORKSHOP_EVIDENCE + '/' + name + '.png' })
  }
  const preview = dlg.locator('.return-review pre')
  const download = async (label) => {
    const pending = page.waitForEvent('download')
    await action(label).click()
    const file = await pending
    const value = fs.readFileSync(await file.path(), 'utf8')
    assert.equal(value, read('brief.md'))
    assert.equal(value, await preview.textContent())
    return { name: file.suggestedFilename(), value }
  }
  t.after(() => assert.deepEqual(errors, []))
  async function propose() {
    await click('Compare outcomes →')
    await click(answer)
    await submitAnswers()
    await click('Review proposal')
  }
  async function submitAnswers() {
    await click('Review answers →')
    const receipt = page.waitForResponse(
      (response) => response.url().endsWith('/prompts') && response.request().method() === 'POST',
    )
    await click('Send answers')
    assert.ok((await receipt).ok())
    assert.equal((await session('next', 8)).proposal, true)
  }
  return {
    read,
    session,
    state,
    frame,
    action,
    click,
    dlg,
    page,
    uploads,
    download,
    snap,
    propose,
    submitAnswers,
  }
}

async function startHandoff(t, prior = false) {
  const demo = await rehearsal(t)
  const { action, click, dlg, page } = demo
  await click('Grill this decision')
  await click('Record outcome →')
  await click('Open question')
  await dlg.getByLabel('What is still unresolved?').fill(question)
  await page.keyboard.press('Escape')
  if (prior) {
    await demo.propose()
    await action('Close').click()
    await click('← Back to writing')
  }
  await click('Sticky notes · 2')
  await dlg.getByLabel('Kind of note').selectOption('Objection')
  await dlg.getByLabel('Sticky note').fill(objection)
  await click('Add sticky · Q1')
  await action('Close').click()
  await click('Compare outcomes →')
  await click(prior ? 'Lock at approval' : answer)
  await click('← Back to writing')
  await click('Final brief ↗')

  return demo
}

test('all four blockers can coexist without replacing a pending proposal', async (t) => {
  const { action, click, dlg, uploads, state, snap } = await startHandoff(t, true)
  await dlg
    .getByText(/sticky note changes, unsent answers, the pending proposal, and an unfinished Grill/)
    .waitFor()
  await snap('all-four')
  await action('Save notes').click()
  await action('Review answers').click()
  await click('Reset local answers')
  await click('Edit brief')
  await click('Final brief ↗')
  await action('Review proposal').click()
  await dlg.getByText(answer, { exact: true }).first().waitFor()
  await action('Keep in draft').click()
  await action('Keep in draft').waitFor({ state: 'hidden' })
  await click('Final brief ↗')
  await action('Resume grill · Q1').click()
  assert.equal(await dlg.getByLabel('What is still unresolved?').inputValue(), question)
  assert.deepEqual(
    uploads.map((x) => x.action),
    ['save', 'keep'],
  )
  assert.ok(state().notes.some((note) => note.text === objection))
  assert.equal(state().returnKey, undefined)
})

test('a phone user returns notes, a choice and a paused Grill without losing dissent', async (t) => {
  const demo = await startHandoff(t)
  const { frame, action, click, dlg, page, uploads, download, snap } = demo
  const submit = action('Return to Poteto mode')
  assert.ok(await submit.isDisabled())
  assert.equal(await action('Download Markdown').count(), 0)
  await dlg.getByText(/sticky note changes, unsent answers, and an unfinished Grill/).waitFor()
  await snap('after')
  const saved = dlg.getByText(/Saved Markdown/)
  await saved.click()
  const first = await download('Download saved v1 only')
  assert.ok(!first.value.includes(objection))
  assert.ok(!first.value.includes(question))
  const { promise: held, resolve: release } = Promise.withResolvers()
  await page.route(
    '**/api/*/brief',
    async (route) => {
      await held
      await route.continue()
    },
    { times: 1 },
  )
  await action('Save notes').click()
  assert.ok(await action('Download saved v1 only').isDisabled())
  assert.ok(await submit.isDisabled())
  release()
  await action('Review answers').waitFor()
  await dlg.locator('.return-review .primary:enabled').waitFor()
  await dlg.getByText(/excludes unsent answers and an unfinished Grill/).waitFor()
  await dlg.getByText('Notes saved. The brief stays at v1.').waitFor()
  const second = await download('Download saved v1 only')
  assert.notEqual(first.name, second.name)
  assert.ok(second.value.includes(objection))
  assert.ok(!second.value.includes(question))
  assert.ok(!second.value.includes('Working choice · ' + answer))
  assert.equal(uploads.length, 1)
  assert.ok(!JSON.stringify(uploads).includes(question))
  await saved.click()
  await snap('after-notes')
  await action('Review answers').click()
  assert.equal(
    await frame.getByRole('button', { name: answer, exact: true }).getAttribute('aria-pressed'),
    'true',
  )
  await demo.submitAnswers()
  await action('Keep in draft').waitFor()
  await action('Close').click()
  await click('Final brief ↗')
  await action('Review proposal').click()
  await action('Keep in draft').click()
  await frame.locator('.brief-actions').getByText('Draft v2').waitFor()
  await click('Final brief ↗')
  await action('Resume grill · Q1').click()
  assert.equal(await dlg.getByLabel('What is still unresolved?').inputValue(), question)
  assert.ok(await action('Record in brief').isDisabled())
  await action('Continue with v2').click()
  await action('Record in brief').click()
  await frame.locator('.brief-actions').getByText('Draft v3').waitFor()
  await click('Final brief ↗')
  await snap('ready')
  const final = await download('Download Markdown')
  assert.ok(await submit.isEnabled())
  assert.equal(demo.state().returnKey, undefined)
  await submit.click()
  await dlg.getByText(/Ready for Poteto mode/).waitFor()
  const event = await demo.session('watch', 1)
  assert.equal(event.caller.playbook, 'Feature')
  assert.equal(event.event, 'alignment')
  for (const text of [
    question,
    objection,
    'Working choice · ' + answer,
    'Disputed proof',
    'If the buyer never approves B',
  ])
    assert.ok(final.value.includes(text), text)
  assert.ok(demo.read('poteto.md').endsWith(final.value))
  if (process.env.WORKSHOP_EVIDENCE)
    for (const [key, value] of Object.entries({
      initial: first.value,
      notes: second.value,
      final: final.value,
      packet: demo.read('poteto.md'),
    }))
      fs.writeFileSync(process.env.WORKSHOP_EVIDENCE + '/' + key + '.txt', value)
})

for (const decision of ['Keep', 'Reject'])
  test(decision + ' proposal leaves local wording intact and unsent', async (t) => {
    const version = decision === 'Keep' ? 2 : 1
    const { read, state, frame, action, click, uploads, snap, propose } = await rehearsal(t)
    await propose()
    await action('Close').click()
    await click('← Back to writing')
    await click('Markdown')
    await frame.getByLabel('Markdown source').fill(state().brief + '\n\n' + objection)
    await click('Final brief ↗')

    await action('Review proposal').click()
    if (decision === 'Keep') await snap('proposal-with-edit')
    await action(decision + ' proposal').click()
    await action('Review with v' + version).waitFor()
    assert.deepEqual(Object.keys(uploads[0]).sort(), ['action', 'key'])
    assert.ok(!read('brief.md').includes(objection))
    await action('Review with v' + version).click()
    await action('Close').click()
    assert.ok((await frame.getByLabel('Markdown source').inputValue()).endsWith(objection))
    await click('Final brief ↗')
    await action('Review changes').click()
    await action('Save draft').click()
    await frame
      .locator('.brief-actions')
      .getByText('Draft v' + (version + 1))
      .waitFor()
    assert.ok(read('brief.md').includes(objection))
    assert.ok(!state().base.questions[0].picked)
  })

test('a saved rule that contradicts an answer points back to its exact passage', async (t) => {
  const passage = 'Printing now wastes 800 posters.'
  const { frame, action, click, dlg, snap, propose, page, download } = await rehearsal(t, passage)
  await propose()
  await action('Keep in draft').click()
  await frame.getByText(/Reconcile before handoff/).waitFor()
  await click('← Back to writing')
  await click('Final brief ↗')
  await snap('wording')
  assert.match(await dlg.innerText(), /Lock at approval.*Hold if logged before claim/)
  assert.ok(await action('Download Markdown').isDisabled())
  assert.ok(await action('Return to Poteto mode').isDisabled())
  await action('Review passage · Q1').click()
  await frame.locator('.ProseMirror:focus').waitFor()
  assert.equal(await frame.locator('.ProseMirror').evaluate(() => window.getSelection().toString()), passage)
  const correction = 'Wait for buyer approval of the corrected poster.'
  await page.keyboard.insertText(correction)
  await click('Save draft')
  await frame.locator('.brief-actions').getByText('Draft v3').waitFor()
  await click('Final brief ↗')
  assert.ok(await action('Return to Poteto mode').isEnabled())
  const corrected = await download('Download Markdown')
  assert.ok(corrected.value.includes(correction))
  assert.ok(!corrected.value.includes(passage))
  assert.ok(!corrected.value.includes('Working choice · ' + answer))
})
