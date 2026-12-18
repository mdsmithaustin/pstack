import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { chromium } from 'playwright'
import { createHash } from 'node:crypto'

const launcher = path.resolve(import.meta.dirname, '../../../skills/workshop/scripts/workshop.mjs')
const build = execFileSync(process.execPath, [launcher, 'prepare'], { encoding: 'utf8' }).trim()
const { run } = await import(build + '/session.mjs')
const cases = JSON.parse(fs.readFileSync(import.meta.dirname + '/cases.json'))
const behaviors = [
  [
    'Research',
    'Interview leavers before changing the offer.',
    'Reverse the change now.',
    'Existing survey responses must remain attributable to their cohort.',
    'A trial exit has no survey response.',
  ],
  [
    'Feature',
    'Print 800 copies of A.',
    'Hold the slot for a new approval.',
    'Do not print an unapproved file.',
    'The correction arrives before booking.',
  ],
  [
    'Prototype',
    'A second attempt is created.',
    'Return the existing receipt if paid.',
    'Keep the purchase reference across retries.',
    'The first attempt succeeded despite the timeout.',
  ],
  [
    'Bug fix',
    'The restored account becomes visible.',
    'Keep it hidden until deletions replay.',
    'Honor confirmed deletions.',
    'The recovery image predates the deletion.',
  ],
  [
    'Feature',
    'Focus returns to the summary.',
    'Focus returns to the retry control.',
    'Announce the time remaining on the hold.',
    'The payment window closes with thirty seconds left.',
  ],
  [
    'Multi-phase plan',
    'The old creation triggers a shipment.',
    'The recorded cancellation prevents a new shipment.',
    'At most one warehouse ships order 41.',
    'Cancellation arrives before creation.',
  ],
  [
    'Feature',
    'The existing link still downloads the file.',
    'The request is refused after removal.',
    'Log the access decision.',
    'The contractor opens an unexpired link after removal.',
  ],
  [
    'Investigation',
    'The action is refused during the outage.',
    'A responder sees the emergency approval flow.',
    'Record every emergency approval.',
    'The approval cache is an hour old.',
  ],
]

function fixture(i, mode) {
  const [type, domain, title, situation, prompt, a, b, why, gap] = cases[i]
  const [playbook, first, second, preserve, example] = behaviors[i]
  const existing = mode !== 'new'
  const point = {
    ...(existing
      ? { current: first, evidence: 'Simulated observation ' + i + ' · ' + example, preserve }
      : {}),
    ...(mode !== 'existing' ? { hypothesis: second } : {}),
  }
  const event = { actor: 'Operator', action: 'Check the outcome' }
  return {
    brief: situation + '\n\n' + prompt,
    context: {
      caller: { item: type + ' · ' + domain, playbook },
      startingPoints: { Q1: point },
      ...(existing ? { decisions: [preserve], acceptedRevision: 'Prior-' + i } : {}),
      openQuestions: [gap],
    },
    design: {
      focus: 'Interview',
      title,
      summary: situation,
      start: 'Before',
      questions: [{ id: 'Q1', prompt, situation, options: [a, b], answer: 0, when: '', why }],
      edges: [first, second].map((result, k) => ({
        ...event,
        from: 'Before',
        to: 'Result ' + k,
        when: 'Q1=' + k,
        event: result,
      })),
      cases: [{ title: example, steps: [event] }],
      views: ['Interview', 'Replay'],
      tasks: [],
      unknowns: [],
    },
  }
}

const browser = await chromium.launch({ executablePath: process.env.CHROME })
const root = fs.mkdtempSync(path.join(os.tmpdir(), 'journey-grid-'))
const mock = 'https://www.figma.com/board/abcdefghijklmnopqrstuvwxyz?node-id='
async function journey(i, mode, route, pick) {
  const spec = route.includes('Spec')
  const jam = route.includes('FigJam')
  const dir = path.join(root, 'session-' + i + '-' + mode + '-' + route + '-' + pick)
  const session = (cmd, arg) => run(cmd, dir, arg)
  const read = (file) => fs.readFileSync(path.join(dir, file), 'utf8')
  const save = (file, value) => fs.writeFileSync(path.join(dir, file), JSON.stringify(value))
  const input = fixture(i, mode)
  const {
    caller,
    startingPoints: { Q1: point },
    openQuestions: [gap],
  } = input.context
  const [, , , , , a, b, why] = cases[i]
  fs.writeFileSync(dir + '.json', JSON.stringify(input))
  const viewport =
    route === 'local' ? { width: 390, height: 844 } : { width: i % 2 ? 1360 : 980, height: 930 }
  const page = await browser.newPage({ viewport })
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  page.setDefaultTimeout(8000)
  const f = page.frameLocator('#artifact')
  const button = (name) => f.getByRole('button', { name, exact: true }).first()
  const click = (name) => button(name).click()
  const dlg = f.locator('dialog[open]')
  const version = (n) =>
    f
      .locator('.brief-actions')
      .getByText('Draft v' + n)
      .waitFor()
  try {
    const { url } = await session('open', dir + '.json')
    const before = read('brief.md')
    assert.ok(before.includes(gap))
    assert.ok(!before.includes('Working choice ·'))
    await page.goto(url)
    const start = f.locator('.starting-point').first()
    const checkContext = async () => {
      await start.waitFor()
      const visible = await start.innerText()
      if (point.preserve) assert.ok(visible.includes('Preserve · ' + point.preserve))
      if (point.hypothesis) assert.ok(visible.includes('Hypothesis · ' + point.hypothesis))
      if (!point.current) assert.equal(await start.locator('summary').count(), 0)
    }
    await checkContext()
    if (point.current) {
      await start.locator('summary').click()
      const expanded = await start.innerText()
      for (const detail of Object.values(point)) assert.ok(expanded.includes(detail))
    }
    await click('Edit brief')
    await checkContext()
    let n = 1
    if (spec || jam) {
      const common = { checked: new Date().toISOString(), token: 'local-test' }
      if (spec)
        save('native-spec.json', {
          ...common,
          url: mock + '5-1',
          base: { body: input.brief },
          sent: input.brief,
          remote: {
            id: '5:1',
            header: '# ' + input.design.title,
            body: input.brief + '\n\nExample · ' + behaviors[i][4],
          },
        })
      if (jam)
        save('native-jam-Q1.json', {
          ...common,
          url: mock + '6-1',
          remote: { id: '6:1', cards: [{ id: '6:2', text: why }] },
        })
      await click('Figma exchange')
      if (spec) {
        await click('Review in brief →')
        assert.equal(read('brief.md'), before)
        await dlg.getByRole('button', { name: 'Save draft' }).click()
        await version(++n)
      }
    }
    if (jam) {
      if (spec) await click('Figma exchange')
      await click('FigJam · Gather ideas')
      await click('Keep as objection')
    } else {
      await click('Sticky notes · 0')
      await dlg.getByLabel('Sticky note').fill(why)
      await dlg.getByLabel('Kind of note').selectOption('Objection')
      await click('Add sticky · Q1')
    }
    await dlg.getByRole('button', { name: 'Save draft' }).click()
    await dlg.locator('.modal-head button.primary').waitFor({ state: 'hidden' })
    await click('Close')
    await click('Guided interview')
    await checkContext()
    await click([a, b][pick])
    await click('Review answers →')
    await click('Send answers')
    await page.waitForTimeout(150)
    assert.equal((await session('next', 8)).proposal, true)
    await dlg.getByText('Simulated example').waitFor()
    assert.ok((await dlg.locator('.proposal-example').innerText()).includes(behaviors[i][1 + pick]))
    await click('Keep in draft')
    await version(++n)
    await click('Grill this decision')
    await click('Record outcome →')
    await click('Open question')
    const followUp = 'Who can verify this example? ' + behaviors[i][4]
    await dlg.getByLabel('What is still unresolved?').fill(followUp)
    await click('Record in brief')
    await version(++n)
    await click('Final brief ↗')
    await click('Return to Poteto mode')
    await dlg.getByText(/Ready for Poteto mode/).waitFor()
    const returned = await session('watch', 1)
    assert.equal(returned.event, 'alignment')
    assert.deepEqual(returned.caller, caller)
    const packet = read('poteto.md'),
      brief = read('brief.md')
    for (const s of [
      caller.item,
      caller.playbook,
      'Working choice · ' + [a, b][pick],
      'Objection · Q1 · ' + why,
      gap,
      followUp,
      ...Object.values(point),
      behaviors[i][1 + pick],
    ])
      assert.ok(brief.includes(s), s)
    assert.equal(brief.includes('Previously accepted'), mode !== 'new')
    assert.equal(brief.includes('Hypothesis to test'), mode !== 'existing')
    assert.equal(brief.includes('Current behavior'), mode !== 'new')
    assert.equal(brief.includes(mock + '6-2'), jam)
    assert.equal(brief.includes(mock + '5-1'), spec)
    assert.equal(brief.includes('Example · ' + behaviors[i][4]), spec)
    assert.ok(packet.endsWith(brief))
    assert.ok(packet.includes(createHash('sha256').update(brief).digest('hex')))
    assert.match(packet, /implementation authorization are both outstanding/)
    const { key, digest } = returned
    const receipt = dir + '/readback.json'
    for (const [role, by] of [
      ['alignment', 'Alignment'],
      ['caller', caller.playbook],
    ]) {
      const { evidence } = await session('watch', 1)
      save('readback.json', {
        role,
        by,
        key,
        digest,
        evidence,
        readback: behaviors[i][1 + pick],
        concerns: gap,
      })
      await session('ack', receipt)
    }
    const received = await session('watch', 1)
    assert.deepEqual(
      received.acknowledgments.map((a) => a.by),
      ['Alignment', caller.playbook],
    )
    assert.ok(received.acknowledgments.every((a) => a.concerns === gap))
    assert.equal(read('poteto.md'), packet)
    assert.deepEqual(errors, [])
    console.log('PASS', caller.item, mode, route, 'choice ' + (pick + 1), caller.playbook)
  } catch (e) {
    console.error(
      'Failed',
      caller.item,
      mode,
      route,
      pick,
      (
        await f
          .locator('body')
          .innerText({ timeout: 900 })
          .catch(() => '')
      ).slice(-520),
    )
    throw e
  } finally {
    await page.close()
    if (fs.existsSync(dir + '/state.json')) await session('close')
  }
}

try {
  const todo = []
  for (let i = 0; i < cases.length; i++)
    for (const mode of ['new', 'existing', 'mixed'])
      for (const route of ['local', 'Spec', 'FigJam', 'Spec + FigJam'])
        for (const pick of [0, 1]) todo.push([i, mode, route, pick])
  while (todo.length) {
    const batch = await Promise.allSettled(todo.splice(0, 4).map((args) => journey(...args)))
    const failed = batch.find((result) => result.status === 'rejected')
    if (failed) throw failed.reason
  }
} finally {
  await browser.close()
  fs.rmSync(root, { recursive: true, force: true })
}
