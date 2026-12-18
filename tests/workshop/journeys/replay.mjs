import { execFileSync } from 'node:child_process'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { chromium } from 'playwright'

export async function replay(steps) {
  const tool = path.resolve(import.meta.dirname, '../../../skills/workshop/scripts/workshop.mjs')
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-witness-'))
  const run = (cmd, ...args) =>
    JSON.parse(execFileSync(process.execPath, [tool, cmd, dir, ...args], { encoding: 'utf8' }))
  const read = (file) => fs.readFileSync(path.join(dir, file), 'utf8')
  const state = () => JSON.parse(read('state.json'))
  const browser = await chromium.launch({ executablePath: process.env.CHROME })
  try {
    const info = run('open', path.resolve(import.meta.dirname, '../press.json'))
    const page = await browser.newPage({ viewport: { width: 1360, height: 920 } })
    page.setDefaultTimeout(9500)
    const f = page.frameLocator('#artifact')
    const click = (name) => f.getByRole('button', { name, exact: true }).first().click()
    const dlg = f.locator('dialog[open]')
    await page.goto(info.url)
    const objection = 'Do not promise a slot before the log confirms it.'
    const decision = 'Read the log before confirming the booking.'
    const expectDraft = async (n) =>
      f
        .locator('.brief-actions')
        .getByText('Draft v' + n)
        .waitFor()
    const initial = state().brief
    let edits = 0,
      local = false,
      returned = false,
      request
    const answer = dir + '/answer.json'
    const reply = () => run('reply', answer)
    const close = () => dlg.getByRole('button', { name: 'Close' }).click()
    let picked = false,
      raised = false,
      recorded = false,
      stale = false
    for (const step of steps) {
      const before = state()
      switch (step) {
        case 'Pick':
          await click('Compare outcomes →')
          await click('Hold if logged before claim')
          local = true
          break
        case 'Submit':
          await click('Review answers →')
          await click('Send answers')
          await page.waitForTimeout(200)
          assert.equal(run('next', '8').proposal, true)
          break
        case 'Keep':
          await click('Review proposal')
          await click('Keep in draft')
          await expectDraft(before.n + 1)
          await click('← Back to writing')
          local = false
          picked = true
          stale = recorded
          break
        case 'Reject':
          await click('Reset all unsent answers')
          await click('← Back to writing')
          local = false
          break
        case 'Ask':
          await click('Grill this decision')
          await click('Ask for an example')
          await page.waitForTimeout(200)
          request = run('next', '8')
          assert.ok(request.pending)
          fs.writeFileSync(
            answer,
            JSON.stringify({ key: request.key, reply: 'What about clock ties?', changes: [] }),
          )
          break
        case 'Reply':
          if (before.pending) {
            reply()
            await dlg.locator('.grill-answer').waitFor()
            await click('Back without recording')
          } else {
            const snapshot = read('state.json')
            assert.throws(reply, /Stale revision/)
            assert.equal(read('state.json'), snapshot)
          }
          break
        case 'Record':
          await click('Grill this decision')
          await click('Record outcome →')
          await dlg.getByLabel('What should happen?').fill(decision)
          await dlg.getByLabel('Why this choice?').fill('Clock ties are ambiguous.')
          await dlg.getByLabel('Example and expected result').fill('41 precedes 42. Keep A.')
          await click('Record in brief')
          await expectDraft(before.n + 1)
          if (returned) {
            assert.equal(fs.existsSync(dir + '/poteto.md'), false)
            assert.equal(run('status').potetoReturn, undefined)
          }
          recorded = true
          break
        case 'BringObjection':
          fs.writeFileSync(
            dir + '/native-jam-Q1.json',
            JSON.stringify({
              url: 'https://www.figma.com/board/abcdefghijklmnopqrstuvwxyz?node-id=9-1',
              token: 'synthetic',
              checked: new Date().toISOString(),
              remote: { id: '9:1', cards: [{ id: '9:2', text: objection }] },
            }),
          )
          await click('Figma exchange')
          await click('FigJam · Gather ideas')
          await click('Keep as objection')
          await dlg.getByRole('button', { name: 'Save draft' }).click()
          await dlg.locator('.modal-head button.primary').waitFor({ state: 'hidden' })
          await click('Close')
          raised = true
          break
        case 'Edit':
          if (!edits) await click('Markdown')
          const source = f.getByLabel('Markdown source')
          await source.fill(++edits === 1 ? initial + '\n\nThe printer may be offline.' : initial)
          await click('Save draft')
          await expectDraft(before.n + 1)
          picked = false
          stale = recorded && edits === 1
          break
        case 'Return':
          await click('Final brief ↗')
          if (local) {
            assert.ok(await dlg.getByRole('button', { name: 'Return to Poteto mode' }).isDisabled())
            assert.equal(fs.existsSync(dir + '/poteto.md'), false)
            break
          }
          if (request && !recorded) await dlg.getByText(/Discussed in Grill/).waitFor()
          await click('Return to Poteto mode')
          await dlg.getByText(/Ready for Poteto mode/).waitFor()
          assert.equal(run('watch', '1').event, 'alignment')
          assert.ok(read('poteto.md').endsWith(read('brief.md')))
          assert.match(read('poteto.md'), /implementation authorization are both outstanding/)
          assert.ok(!read('poteto.md').includes('What about clock ties?'))
          returned = true
          await close()
          break
        default:
          throw Error('Unhandled action ' + step)
      }
      assert.equal(!!state().base.questions[0].picked, picked, step)
      assert.equal(read('brief.md').includes(objection), raised, step)
      assert.equal(read('brief.md').includes(decision), recorded, step)
      assert.equal(read('brief.md').includes('Recheck previous discussion'), stale, step)
    }
    console.log('Browser replay passed', steps.join(' → '))
  } finally {
    await browser.close()
    if (fs.existsSync(dir + '/state.json')) run('close')
    fs.rmSync(dir, { recursive: true, force: true })
  }
}
