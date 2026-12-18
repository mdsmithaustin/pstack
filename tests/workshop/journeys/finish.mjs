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

async function rehearsal(t, { passage, reviewers } = {}) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'finish-'))
  const dir = root + '/session'
  const input = JSON.parse(fs.readFileSync(import.meta.dirname + '/../press.json'))
  if (reviewers) input.reviewers = reviewers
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
  async function submitAnswers(reason) {
    await click('Review answers →')
    if (reason) await frame.getByLabel(/Why these choices/).fill(reason)
    const receipt = page.waitForResponse(
      (response) => response.url().endsWith('/prompts') && response.request().method() === 'POST',
    )
    await click('Send answers')
    assert.ok((await receipt).ok())
    assert.equal((await session('next', 8)).proposal, true)
  }
  return {
    browser,
    ackFile: root + '/ack.json',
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
  await click('Reset all unsent answers')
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
  const { frame, action, click, dlg, snap, propose, page, download } = await rehearsal(t, { passage })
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

test('a late objection reopens review through the original caller without changing the returned brief', async (t) => {
  const { session, read, state, frame, action, click, dlg, page, propose, ackFile } = await rehearsal(t, {
    reviewers: ['Support', 'Press', 'Buyer', 'Shipping', 'Dispatch'],
  })
  const concern = 'I disagree. Keep my slot until I approve the correction. A later run misses the festival.'
  const status = dlg.getByRole('status')
  const quote = status.locator('q')
  await propose()
  await action('Keep in draft').click()
  await frame.locator('.brief-actions').getByText('Draft v2').waitFor()
  await click('← Back to writing')
  await click('Final brief ↗')
  await action('Return to Poteto mode').click()
  await dlg.getByText(/Ready for Poteto mode/).waitFor()
  const packet = read('poteto.md')
  const final = read('brief.md')
  const { key, digest } = await session('watch', 1)
  const ack = async (role, by, readback, concerns) => {
    const evidence = role === 'reviewer' ? undefined : (await session('watch', 1)).evidence
    fs.writeFileSync(ackFile, JSON.stringify({ role, by, key, digest, evidence, readback, concerns }))
    const { acknowledgments } = await session('ack', ackFile)
    await dlg.getByText('Readbacks · ' + acknowledgments.length, { exact: true }).waitFor()
  }
  await ack('reviewer', 'Support', 'Call the buyer if a hold costs them the slot.')
  await ack('reviewer', 'Press', 'A hold reserves no slot. Require a fresh claim after approval.')
  await ack('alignment', 'Alignment', 'Keep the hold rule. Slot availability is not modeled.')
  await ack('caller', 'Feature', 'I received the no-reservation rule and its examples.')

  assert.match(await status.innerText(), /Feature received this brief through Alignment/)
  assert.equal(await quote.count(), 0)
  await ack('reviewer', 'Buyer', 'I would expect the hold to preserve our original time.', concern)
  await page.setViewportSize({ width: 320, height: 720 })
  await page.reload()
  await click('Final brief ↗')
  await dlg.getByRole('heading', { name: 'Brief in review' }).waitFor()
  assert.match(await status.innerText(), /another review by Alignment, then Feature/)
  assert.match(await status.innerText(), /Buyer · Concern outside the brief/)
  assert.doesNotMatch(await status.innerText(), /Ready for Poteto mode|Feature received/)
  assert.equal(await quote.textContent(), concern)
  assert.ok(
    await quote.evaluate(
      (el) => el.getBoundingClientRect().bottom <= el.closest('dialog').getBoundingClientRect().bottom,
    ),
  )
  await ack('alignment', 'Alignment', 'The owner still needs to decide on capacity.')
  assert.match(await status.innerText(), /Alignment reviewed the new feedback. Feature reviews next/)
  await ack('caller', 'Feature', 'I received the objection. The owner still needs to decide.')
  assert.match(await status.innerText(), /Feature received the new feedback through Alignment/)
  assert.match(await status.innerText(), /Owner approval and permission to implement are still required/)
  assert.equal(await quote.textContent(), concern)
  await dlg.getByText('Readbacks · 7').click()
  assert.equal(await dlg.getByText(/Superseded/).count(), 2)
  await dlg.getByText('I received the objection. The owner still needs to decide.').waitFor()
  await ack('reviewer', 'Shipping', 'I received the revised proof.')
  assert.equal(await quote.textContent(), concern)
  assert.match(await status.innerText(), /another review by Alignment/)
  const extra = 'Can we deliver on time? <img src=x>' + 'x'.repeat(260)
  await ack('reviewer', 'Dispatch', 'Delivery depends on the print run.', extra)
  assert.match(await status.innerText(), /Dispatch · Latest of 2 concerns/)
  assert.ok((await quote.textContent()).endsWith('…'))
  const ledger = dlg.locator('details[open]')
  await ledger.getByText(extra, { exact: true }).waitFor()
  await ledger.getByText(concern, { exact: true }).waitFor()
  assert.equal(await dlg.locator('img').count(), 0)
  assert.ok(await dlg.evaluate((el) => el.scrollWidth <= el.clientWidth))
  assert.equal(read('poteto.md'), packet)
  assert.equal(read('brief.md'), final)
  assert.equal(state().context.acceptedRevision, undefined)
  await session('writeBrief', {
    action: 'save',
    key,
    brief: state().brief + '\n\nConfirm the delivery date.',
    notes: state().notes,
  })
  await action('Return to Poteto mode').waitFor()
  assert.equal(await dlg.getByText(/Readbacks ·/).count(), 0)
  await action('Return to Poteto mode').click()
  await dlg.getByText(/Ready for Poteto mode/).waitFor()
  assert.doesNotMatch(await dlg.innerText(), /Keep my slot|Feature received|Superseded/)
  const next = await session('watch', 1)
  assert.deepEqual(next.acknowledgments, [])
  assert.equal(next.caller.playbook, 'Feature')
  assert.notEqual(next.key, key)
})

test('a second browser sees the submitted answer while a local replacement stays out of the brief', async (t) => {
  const { browser, page, frame, click, action, read, submitAnswers, session } = await rehearsal(t)
  const localText = 'Call the buyer privately before changing the booking.'
  const posts = []
  page.on('request', (r) => {
    if (r.method() === 'POST') posts.push({ url: r.url(), body: r.postData() })
  })
  const checkPeer = async (label) => {
    const peer = await browser.newPage({ viewport: { width: 320, height: 720 } })
    try {
      peer.setDefaultTimeout(7000)
      await peer.goto(page.url())
      const ui = peer.frameLocator('#artifact')
      await ui.getByRole('button', { name: 'Guided interview', exact: true }).click()
      const option = ui.getByRole('button', { name: answer, exact: true })
      await option.waitFor()
      assert.equal(await option.getAttribute('aria-pressed'), String(Boolean(label)))
      if (label)
        await ui.locator('.answer').filter({ has: option }).getByText(label, { exact: true }).waitFor()
      assert.ok(!(await ui.locator('body').innerText()).includes(localText))
    } finally {
      await peer.close()
    }
  }
  const marker = frame.locator('.answer:has(.pick[aria-pressed=true]) small').last()
  await click('Guided interview')
  await click(answer)
  assert.equal(await marker.innerText(), 'Local answer')
  await checkPeer()
  await submitAnswers()
  await action('Keep in draft').waitFor()
  await action('Close').click()
  await click('Guided interview')
  await frame.getByText('Answers sent for review', { exact: true }).waitFor()
  assert.equal(await marker.innerText(), 'Shared proposal')
  const proposal = read('state.json')
  await page.setViewportSize({ width: 320, height: 720 })
  await click('Other')
  const field = frame.getByLabel('Your own answer', { exact: true })
  await field.fill(localText)
  assert.equal(await marker.innerText(), 'Local answer')
  assert.equal(await frame.locator('.answer-prior').innerText(), 'Sent for review · ' + answer)
  await checkPeer('Shared proposal')
  assert.equal(await field.inputValue(), localText)
  assert.equal(read('state.json'), proposal)
  const chat = page.locator('#chatInput')
  await page.getByText('Conversation', { exact: true }).first().click()
  const question = 'How do we know which proof is approved?'
  await chat.fill(question)
  const receipt = page.waitForResponse((r) => r.url().endsWith('/prompts') && r.request().method() === 'POST')
  await chat.press('Enter')
  assert.ok((await receipt).ok())
  const pending = await session('next', 8)
  assert.ok(!JSON.stringify(pending).includes(localText))
  await session('reply', { key: pending.key, reply: 'Check the approval record.', changes: [] })
  await page.getByText('Conversation', { exact: true }).first().click()
  await frame
    .getByText(/Update 2 · Review feedback/)
    .first()
    .waitFor()
  assert.equal(await field.inputValue(), localText)
  await click('Reset all unsent answers')
  assert.equal(await marker.innerText(), 'Shared proposal')
  await click('Edit brief')
  await click('Review proposal')
  await action('Keep in draft').click()
  await frame.locator('.brief-actions').getByText('Draft v2').waitFor()
  await click('Guided interview')
  assert.equal(await marker.innerText(), 'Shared draft')
  assert.doesNotMatch(await frame.locator('footer').innerText(), /this tab/)
  await checkPeer('Shared draft')
  await click('Edit brief')
  await click('Final brief ↗')
  await action('Return to Poteto mode').click()
  await frame.getByText(/Ready for Poteto mode/).waitFor()
  assert.equal((await session('watch', 1)).caller.playbook, 'Feature')
  assert.ok(read('brief.md').includes('Working choice · ' + answer))
  assert.ok(read('poteto.md').endsWith(read('brief.md')))
  assert.ok(!read('poteto.md').includes(localText))
  const prompts = posts.filter((p) => p.url.endsWith('/prompts'))
  assert.equal(prompts.length, 2)
  assert.ok(prompts[1].body.includes(question))
  assert.ok(!JSON.stringify(posts).includes(localText))
})

test('a teammate can resume a proposal and return the reason alongside the open objection', async (t) => {
  const { browser, page, click, submitAnswers, read, session } = await rehearsal(t)
  const reason = 'The buyer flagged the date before the press was booked.'
  const objection = 'If the buyer never approves B, how long should the job stay on hold?'
  await click('Guided interview')
  await click(answer)
  await submitAnswers(reason)
  const url = page.url()
  await page.close()
  assert.ok(!read('brief.md').includes(reason))

  const peer = await browser.newPage({ viewport: { width: 320, height: 720 } })
  peer.setDefaultTimeout(7000)
  await peer.goto(url)
  const ui = peer.frameLocator('#artifact')
  const dialog = ui.locator('dialog[open]')
  const press = (name) => ui.getByRole('button', { name, exact: true }).click()
  await press('Review proposal')
  await dialog.getByText(answer, { exact: true }).waitFor()
  await dialog.getByRole('button', { name: 'Decision history' }).click()
  await dialog.getByText(reason, { exact: true }).waitFor()
  await dialog.getByText('Objection · ' + objection, { exact: true }).waitFor()
  await dialog.getByRole('button', { name: 'Close', exact: true }).click()
  await press('Review proposal')
  await press('Keep in draft')
  await ui.locator('.brief-actions').getByText('Draft v2').waitFor()
  await press('Final brief ↗')
  const preview = ui.locator('.return-review pre')
  const final = await preview.textContent()
  const kept = final.split('### Q1 · ')[1].split('\n##')[0]
  assert.ok(kept.includes('Working choice · ' + answer))
  assert.ok(kept.includes('Operator · ' + reason))
  const open = final.split('## Open questions')[1].split('\n##')[0]
  assert.ok(open.includes('Objection · Q1 · ' + objection))
  await press('Return to Poteto mode')
  await ui.getByText(/Ready for Poteto mode/).waitFor()
  assert.deepEqual((await session('watch', 1)).caller, { item: 'Disputed proof', playbook: 'Feature' })
  assert.equal(read('brief.md'), final)
  assert.ok(read('poteto.md').endsWith(final))
})
