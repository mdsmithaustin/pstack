import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import { createHash } from 'node:crypto'
import { setTimeout as delay } from 'node:timers/promises'
import { pathToFileURL } from 'node:url'
import os from 'node:os'
import path from 'node:path'
import { chromium } from 'playwright'

const fault = new URL('./publication-fault.mjs', import.meta.url).href
const cli = path.resolve(import.meta.dirname, '../../skills/workshop/scripts/workshop.mjs')
const call = (...args) => execFileSync(process.execPath, ['--import', fault, cli, ...args], { encoding: 'utf8', stdio: 'pipe' })
const run = (...args) => JSON.parse(call(...args))
const root = call('prepare').trim()
const { attach } = await import(root + '/snapshots.mjs')
const { check, apply } = await import(root + '/patches.mjs')
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-captures-'))
const dir = temp + '/workshop'
const bundle = temp + '/bundle'
const brief = temp + '/brief'
const seed = JSON.parse(fs.readFileSync(import.meta.dirname + '/waitlist.json'))
const write = (name, value) => {
  const file = temp + '/' + name + '.json'
  fs.writeFileSync(file, JSON.stringify(value))
  return file
}
const read = (file) => JSON.parse(fs.readFileSync(file))
const browser = await chromium.launch({ executablePath: process.env.CHROME })
const first = 'https://www.figma.com/design/ABC/Offer?node-id=1-5'
const second = 'https://www.figma.com/design/ABC/branch/XYZ/Offer?node-id=1-5'
const observedAt = '2026-10-14T00:00:00Z'
const a = { url: first.replace('1-5', '1%3A5'), revision: 'r1', observedAt, facts: ['No click'], png: 'a.png' }
const b = { url: 'https://figma.com/file/XYZ/OldTitle?node-id=1-5', revision: 'r3', observedAt, png: 'b.png' }
for (const [i, url] of [first, second].entries())
  seed.design.questions[i].reference = { label: 'Offer ' + i, revision: 'initial', url: url + '&t=temporary' }
a.evidence = { frame: { id: '1:5', name: 'Offer' }, interactions: ['hover'] }
seed.captures = [b, a]
try {
  const page = await browser.newPage()
  page.setDefaultTimeout(8000)
  for (const [i, name] of ['a', 'b', 'c'].entries()) {
    await page.setViewportSize({ width: 80 + i, height: 72 })
    await page.screenshot({ path: temp + '/' + name + '.png' })
  }
  await page.setViewportSize({ width: 1360, height: 960 })
  fs.symlinkSync(temp + '/a.png', temp + '/link.png')
  fs.writeFileSync(temp + '/bad.png', 'bad')
  const model = check(seed.design)
  for (const captures of [
    [{ ...a, evidence: { frame: { id: '1:6' } } }],
    [a, a], [{ ...a, png: '../a.png' }], [{ ...a, png: 'link.png' }], [{ ...a, png: 'bad.png' }],
    [a, { ...b, url: first + '&node-id=1-6' }], [{ ...a, sha256: '0'.repeat(64) }],
    [{ ...a, url: first.replace('figma.com', 'figma.com.example.org') }],
    [{ ...b, url: first.replace('1-5', '1-7') }],
  ]) assert.throws(() => attach(model, captures, temp, temp))
  const shared = structuredClone(model)
  shared.questions[1].reference.url = first
  assert.deepEqual(attach(shared, [a], temp, temp).changes, ['Q1', 'Q2'])

  const notes = [{
    id: crypto.randomUUID(), question: 'Brief', text: 'Check expiry', group: 'Offer',
    source: 'Workshop', disposition: 'Question',
  }]
  const info = run('open', brief, write('brief', { brief: 'Hold the offer.', notes }))
  const frame = page.frameLocator('#artifact')
  const button = (name) => frame.getByRole('button', { name, exact: true }).first()
  const status = () => run('status', brief)
  async function review(action = 'Keep in draft') {
    await page.goto(info.url)
    await button('Review proposal').click()
    await button(action).click()
    await frame.locator('.brief-actions').getByText('Draft v').waitFor()
    assert.equal(status().proposal, false)
  }
  const add = (source) => run('revise', brief, write('add', {
    key: status().key, reply: 'Review the offer frame.', changes: [['/sources/-', source]],
  }))
  const source = { id: 'S1', prompt: 'Offer state', reference: { label: 'Offer', revision: 'Initial', url: first } }
  assert.ok(add(source).proposal)
  await review('Reject proposal')
  assert.equal(read(info.design).sources, undefined)
  add(source)
  await review()
  const capture = (item) => run('refresh', brief, write('capture', { key: status().key, captures: [item] }))
  assert.deepEqual(capture(a).changes, ['S1'])
  await review()
  const captured = read(info.design).sources[0]
  assert.ok(captured.reference.snapshot.evidence)
  assert.throws(() => add({ ...captured, id: 'S2' }), /refresh/)
  assert.throws(() => add(source), /sources/)
  assert.throws(() => apply(read(info.design), [['/sources/0', null]]), /Invalid path/)
  add({ ...source, id: 'S2', reference: { ...source.reference, label: 'Branch', url: second } })
  await review()
  assert.deepEqual(capture(b).changes, ['S2'])
  await review()
  run('export', brief, temp + '/transfer')
  const transfer = read(temp + '/transfer/design.json')
  assert.deepEqual(transfer.notes, notes)
  assert.deepEqual(transfer.design.questions, [])
  assert.deepEqual(transfer.design.sources[0], captured)
  assert.equal(transfer.design.sources[1].reference.url, second)
  for (const { reference } of transfer.design.sources)
    assert.ok(fs.existsSync(temp + '/transfer/references/' + reference.snapshot.sha256 + '.png'))

  fs.copyFileSync(process.execPath, path.join(temp, process.platform === 'win32' ? 'grok.exe' : 'grok'))
  const images = brief + '/site/references'
  const stateFile = brief + '/state.json'
  const captureFault = pathToFileURL(temp + '/capture-fault.mjs')
  const captureHash = createHash('sha256').update(fs.readFileSync(temp + '/c.png')).digest('hex')
  const destination = images + '/' + captureHash + '.png'
  fs.writeFileSync(captureFault, `
    import fs from 'node:fs'
    import path from 'node:path'
    const { openSync, writeFileSync, writeSync, linkSync } = fs
    const destination = ${JSON.stringify(destination)}
    let capture
    fs.openSync = (file, flags, ...args) => {
      const fd = openSync(file, flags, ...args)
      if (flags === 'wx' && path.basename(file) === path.basename(destination) &&
          path.basename(path.dirname(file)).startsWith('resume-')) capture = fd
      return fd
    }
    let partial = false
    fs.writeSync = (file, bytes, ...args) => {
      if (file !== capture || !process.env.PARTIAL) return writeSync(file, bytes, ...args)
      if (partial) {
        capture = undefined
        throw Object.assign(Error('Interrupted capture'), { code: 'ENOSPC' })
      }
      partial = true
      return writeSync(file, bytes.subarray(0, 5))
    }
    fs.linkSync = (from, to) => {
      if (to === destination) writeFileSync(to, 'Independent capture', { flag: 'wx' })
      return linkSync(from, to)
    }
  `)
  const input = write('refresh', { key: status().key, captures: [{ ...a, revision: 'r2', png: 'c.png' }] })
  const before = fs.readFileSync(stateFile)
  for (const partial of [true, false]) {
    assert.throws(() => execFileSync(process.execPath, ['--import', captureFault.href, cli, 'refresh', brief, input],
      { env: { ...process.env, PARTIAL: partial ? '1' : '' }, stdio: 'pipe' }), partial ? /Interrupted capture/ : /review changed/i)
    assert.deepEqual(fs.readFileSync(stateFile), before)
    if (partial) {
      assert.equal(fs.existsSync(destination), false)
      assert.ok(!fs.readdirSync(brief).some(name => name.startsWith(captureHash + '.png.displaced-')))
    } else {
      assert.equal(fs.readFileSync(destination, 'utf8'), 'Independent capture')
      fs.unlinkSync(destination)
      assert.equal(run('open', brief).url, info.url)
    }
  }
  for (const keep of [false, true]) {
    const proposal = capture({ ...a, revision: 'r2', png: 'c.png' })
    const active = JSON.parse(execFileSync(process.execPath, [cli, 'open', brief, '--harness', 'grok'], {
      env: { ...process.env, PATH: temp }, timeout: 20000,
    }))
    assert.ok(active.listener)
    const previous = captured.reference.snapshot.sha256
    const proposed = read(proposal.design).sources[0].reference.snapshot.sha256
    assert.notEqual(proposed, previous)
    const saved = fs.readFileSync(stateFile)
    const pageBytes = fs.readFileSync(brief + '/site/index.html')
    const names = fs.readdirSync(images).sort()
    assert.equal(names.length, 3)
    for (const accepted of [false, true]) {
      await page.goto(info.url)
      await button('Review proposal').click()
      const blocked = accepted ? brief + '/site/snapshot.json.blocked' : stateFile + '.blocked'
      fs.mkdirSync(blocked)
      try {
        const result = page.waitForResponse(r => r.url().endsWith('/brief') && r.request().method() === 'POST')
        await button(keep ? 'Keep in draft' : 'Reject proposal').click()
        const response = await result
        assert.equal(response.status(), 409)
        const { error } = await response.json()
        if (accepted) {
          assert.match(error, /review was saved.*Open the review again to finish publishing\. E[A-Z]+:/)
          await frame.getByRole('alert').filter({ hasText: error }).waitFor()
          assert.equal(read(stateFile).draft, null)
        } else {
          assert.doesNotMatch(error, /review was saved/i)
          assert.deepEqual(fs.readFileSync(stateFile), saved)
        }
        assert.deepEqual(fs.readFileSync(brief + '/site/index.html'), pageBytes)
        assert.deepEqual(fs.readdirSync(images).sort(), names)
        for (const name of names)
          assert.deepEqual(fs.readFileSync(images + '/' + name), fs.readFileSync(brief + '/references/' + name))
        assert.deepEqual(status().listener, active.listener)
      } finally {
        fs.rmdirSync(blocked)
      }
    }
    if (keep) {
      const obsolete = images + '/' + previous + '.png'
      const original = fs.readFileSync(obsolete)
      const replacement = fs.readFileSync(images + '/' + proposed + '.png')
      fs.writeFileSync(obsolete + '.incoming', replacement)
      fs.renameSync(obsolete + '.incoming', obsolete)
      assert.throws(() => run('open', brief), /Snapshot digest mismatch/)
      assert.deepEqual(fs.readFileSync(obsolete), replacement)
      assert.deepEqual(status().listener, active.listener)
      fs.writeFileSync(obsolete, original)
    }
    const recovered = run(keep ? 'reopen' : 'open', brief)
    assert.deepEqual(recovered.listener, active.listener)
    assert.equal(read(recovered.design).sources[0].reference.snapshot.sha256, keep ? proposed : previous)
    assert.deepEqual(fs.readdirSync(images).sort(), names.filter(name => name !== (keep ? previous : proposed) + '.png'))
    assert.equal(run('pause', brief).listener, null)
  }

  const session = run('open', dir, write('seed', seed))
  const current = read(session.design)
  const [q1, q2] = current.questions
  const hash = q1.reference.snapshot.sha256
  assert.notEqual(hash, q2.reference.snapshot.sha256)
  assert.equal(q1.reference.url, first)
  assert.equal(q2.reference.url, second)
  assert.throws(() => apply(current, [['/questions/0/reference/url', second]]), /refresh/)
  for (const q of current.questions) q.picked = true
  for (const change of [{ evidence: { ...a.evidence, interactions: ['click'] } }, { png: 'c.png' }, { revision: 'r2' }, { facts: ['Opens confirmation'] }]) {
    const result = attach(current, [{ ...a, ...change }], temp, temp)
    assert.deepEqual(result.changes, ['Q1'])
    assert.equal(result.design.questions[0].picked, undefined)
    assert.equal(result.design.questions[1].picked, true)
    assert.deepEqual(result.design.cases, model.cases)
  }
  const refresh = (captures, key = session.key) => run('refresh', dir, write('update', { key, captures }))
  assert.throws(() => refresh([a], 'old'), /Stale revision/)
  assert.equal(refresh([{ ...a, observedAt: '2026-10-15T00:00:00Z' }]).key, session.key)
  // Simulate a connected workshop without contacting Figma.
  const state = read(dir + '/state.json')
  state.figma = { Q1: first }
  state.checked = observedAt
  fs.writeFileSync(dir + '/state.json', JSON.stringify(state))
  const update = refresh([{ ...a, revision: 'Figma MCP', png: 'c.png' }])
  assert.ok(update.proposal)
  assert.deepEqual(update.changes, ['Q1'])
  assert.equal(read(update.design).questions[0].reference.snapshot.previous.sha256, hash)
  assert.throws(() => run('export', dir, bundle), /Resolve pending/)
  assert.ok(fs.readFileSync(session.spec, 'utf8').includes('references/' + hash + '.png'))
  const image = frame.locator('.frame-evidence img')
  async function width() {
    await image.waitFor()
    return image.evaluate(async (img) => { await img.decode(); return img.naturalWidth })
  }
  await page.goto(session.url)
  assert.equal(await width(), 82)
  const links = frame.locator('.frame-diff a')
  assert.equal(await links.first().getAttribute('href'), 'references/' + hash + '.png')
  assert.equal(await links.last().getAttribute('href'), first)
  assert.equal(await links.last().getAttribute('target'), '_blank')
  assert.match(await links.last().innerText(), /Open latest in Figma/)
  assert.match(await frame.locator('.decision-reference').innerText(), /Offer 0 · Figma /)
  assert.doesNotMatch(await frame.locator('.decision-reference').innerText(), /Figma MCP/)
  const latest = read(update.design).questions[0].reference.snapshot.sha256
  assert.equal(await frame.getByText('View saved image ↗').getAttribute('href'), 'references/' + latest + '.png')
  await button('Review proposal').click()
  await button('Queue discard').click()
  await page.locator('#send').click()
  const discarded = run('next', dir, '8')
  assert.equal(discarded.proposal, false)
  assert.equal(read(discarded.design).questions[0].reference.snapshot.sha256, hash)
  assert.equal(fs.readdirSync(dir + '/site/references').length, 2)
  assert.equal(fs.readdirSync(dir + '/references').length, 4)
  run('export', dir, bundle)
  assert.deepEqual(fs.readdirSync(bundle).sort(), ['brief.md', 'design.json', 'handoff.md', 'references', 'walkthrough.html'])
  assert.equal(fs.readdirSync(bundle + '/references').length, 3)
  const dataFile = bundle + '/references/' + q1.reference.snapshot.evidence + '.json'
  assert.deepEqual(read(dataFile), a.evidence)
  assert.ok(!fs.readFileSync(bundle + '/design.json', 'utf8').includes(session.key))
  const offline = run('open', temp + '/offline', bundle + '/design.json')
  await page.goto(offline.url)
  await page.reload()
  assert.equal(await width(), 80)
  await button('Keep waitlist priority').click()
  await button('Next question →').click()
  await frame.locator('#Q2').waitFor()
  assert.equal(await width(), 81)
  const replay = temp + '/replay'
  try {
    const review = run('open', replay, write('replay', {
      ...seed, walkthrough: [{ title: 'Offer', caption: 'Check delivery', png: 'c.png' }],
    }))
    const screen = read(replay + '/state.json').walkthrough[0]
    const capture = replay + '/site/references/' + screen.sha256 + '.png'
    fs.unlinkSync(capture)
    const source = replay + '/references/' + screen.sha256 + '.png'
    const saved = fs.readFileSync(replay + '/state.json')
    fs.renameSync(source, source + '.held')
    try {
      assert.throws(() => run('close', replay), /ENOENT/)
      assert.equal((await fetch(review.url)).status, 200)
      assert.deepEqual(fs.readFileSync(replay + '/state.json'), saved)
    } finally {
      fs.renameSync(source + '.held', source)
    }
    assert.equal(run('open', replay).url, review.url)
    assert.deepEqual(fs.readFileSync(capture), fs.readFileSync(temp + '/c.png'))
    assert.equal(fs.readdirSync(replay + '/site/references').length, 3)
    async function checkEditor() {
      const response = await fetch(review.url, { headers: { connection: 'close' } })
      assert.equal(response.status, 200)
      assert.equal(response.url, review.url)
      await response.arrayBuffer()
    }
    async function checkRevision(expected) {
      const tab = await browser.newPage()
      try {
        tab.setDefaultTimeout(6500)
        const loaded = tab.waitForResponse(r => new URL(r.url()).pathname.endsWith('/index.html'))
        assert.equal((await tab.goto(review.url)).status(), 200)
        assert.equal(tab.url(), review.url)
        assert.equal((await loaded).status(), 200)
        const payload = JSON.parse(await tab.frameLocator('#artifact').locator('#payload').textContent())
        const snapshot = await tab.request.get(review.url.replace('/session/', '/artifact/') + '/snapshot.json')
        assert.equal(snapshot.status(), 200)
        for (const output of [payload, await snapshot.json()])
          for (const field of ['key', 'sequence', 'workspace']) assert.equal(output[field], expected[field])
      } finally {
        await tab.close()
      }
    }
    const references = path.dirname(capture)
    const other = fs.readFileSync(temp + '/a.png')
    const state = replay + '/state.json'
    const beforeClose = fs.readFileSync(state)
    const blocked = state + '.blocked'
    fs.mkdirSync(blocked)
    try {
      fs.writeFileSync(capture, other)
      assert.throws(() => run('close', replay), /digest mismatch/)
      assert.deepEqual(fs.readFileSync(capture), other)
      await checkEditor()
      fs.copyFileSync(source, capture)
      fs.renameSync(references, references + '.held')
      fs.writeFileSync(references, 'Independent file')
      try {
        assert.throws(() => run('close', replay), /local references directory/)
        assert.equal(fs.readFileSync(references, 'utf8'), 'Independent file')
        await checkEditor()
      } finally {
        fs.unlinkSync(references)
        fs.renameSync(references + '.held', references)
      }
      const edit = replay + '/edit.mjs'
      fs.writeFileSync(edit, `
        import fs from 'node:fs'
        const rename = fs.renameSync
        fs.renameSync = (from, to) => {
          if (from === ${JSON.stringify(state)}) fs.copyFileSync(${JSON.stringify(temp + '/a.png')}, ${JSON.stringify(capture)})
          return rename(from, to)
        }
      `)
      fs.unlinkSync(capture)
      assert.throws(() => execFileSync(process.execPath, ['--import', fault, '--import', pathToFileURL(edit).href, cli, 'close', replay],
        { stdio: 'pipe' }), /digest mismatch/)
      assert.deepEqual(fs.readFileSync(capture), other)
      await checkEditor()
      for (const name of ['index.html', 'snapshot.json']) fs.unlinkSync(replay + '/site/' + name)
      fs.unlinkSync(capture)
      assert.throws(() => execFileSync(process.execPath, ['--import', fault, '--import', pathToFileURL(edit).href, cli, 'close', replay],
        { stdio: 'pipe' }), /digest mismatch/)
      assert.deepEqual(fs.readFileSync(capture), other)
      await checkRevision(JSON.parse(beforeClose))
      fs.unlinkSync(capture)
      assert.throws(() => run('close', replay), /cannot rename/i)
      assert.deepEqual(fs.readFileSync(capture), fs.readFileSync(source))
      assert.deepEqual(fs.readFileSync(state), beforeClose)
      await checkEditor()
    } finally {
      fs.rmdirSync(blocked)
      fs.copyFileSync(source, capture)
    }
    const active = JSON.parse(execFileSync(process.execPath, [cli, 'open', replay, '--harness', 'grok'], {
      env: { ...process.env, PATH: temp }, timeout: 20000,
    }))
    assert.ok(active.listener)
    const replacement = replay + '/replace.mjs'
    await page.goto(review.url)
    const draft = page.locator('#chatInput')
    await draft.fill('Keep this draft')
    const artifact = await (await frame.locator('#payload').elementHandle()).ownerFrame()
    for (const change of ['capture', 'snapshot.json', 'index.html']) {
      const current = read(state)
      const selected = { ...current, key: crypto.randomUUID() }
      const expected = change === 'capture' ? selected : { ...selected, key: crypto.randomUUID() }
      if (change === 'capture') fs.renameSync(source, source + '.held')
      else for (const name of ['snapshot.json', 'index.html']) fs.unlinkSync(replay + '/site/' + name)
      fs.writeFileSync(replacement, `
        import fs from 'node:fs'
        const rename = fs.renameSync
        const link = fs.linkSync
        const state = ${JSON.stringify(state)}
        fs.renameSync = (from, to) => {
          if (from === state) {
            fs.writeFileSync(state, ${JSON.stringify(JSON.stringify(selected))})
            if (${change === 'capture'}) fs.copyFileSync(${JSON.stringify(temp + '/a.png')}, ${JSON.stringify(capture)})
          }
          return rename(from, to)
        }
        fs.linkSync = (from, to) => {
          link(from, to)
          if (to === ${JSON.stringify(replay + '/site/' + change)}) {
            fs.linkSync = link
            fs.writeFileSync(state, ${JSON.stringify(JSON.stringify(expected))})
          }
        }
      `)
      try {
        assert.throws(() => execFileSync(process.execPath, ['--import', pathToFileURL(replacement).href, cli, 'close', replay],
          { stdio: 'pipe' }), change === 'capture' ? /digest mismatch/ : /review changed/i)
        assert.deepEqual(read(state), expected)
        if (change === 'capture') assert.deepEqual(fs.readFileSync(capture), other)
        assert.deepEqual(read(replay + '/site/snapshot.json').restoredRevision,
          { from: current.key, to: expected.key, sequence: current.sequence })
        await checkRevision(expected)
        await artifact.waitForFunction(key => JSON.parse(document.querySelector('#payload').textContent).key === key,
          expected.key, { timeout: 6500 })
        assert.equal(page.url(), review.url)
        assert.equal(await draft.inputValue(), 'Keep this draft')
        assert.deepEqual(run('status', replay).listener, active.listener)
      } finally {
        if (change === 'capture') fs.renameSync(source + '.held', source)
        fs.copyFileSync(source, capture)
      }
    }
    const newImage = await page.screenshot({ clip: { x: 0, y: 0, width: 96, height: 72 } })
    const newHash = createHash('sha256').update(newImage).digest('hex')
    const published = references + '/' + newHash + '.png'
    fs.writeFileSync(replay + '/references/' + newHash + '.png', newImage, { flag: 'wx' })
    const tour = replay + '/site/walkthrough.html'
    const originalTour = fs.readFileSync(tour)
    for (const change of ['startup', 'confirmation', 'walkthrough', 'new capture']) {
      const current = read(state)
      const expected = { ...current, key: crypto.randomUUID() }
      if (change === 'new capture') {
        expected.walkthrough = [...current.walkthrough, { ...screen, sha256: newHash }]
        fs.writeFileSync(published, other, { flag: 'wx' })
      }
      fs.writeFileSync(replacement, `
        import fs from 'node:fs'
        import children from 'node:child_process'
        import http from 'node:http'
        import { syncBuiltinESMExports } from 'node:module'
        const state = ${JSON.stringify(state)}
        const save = () => fs.writeFileSync(state, ${JSON.stringify(JSON.stringify(expected))})
        const rename = fs.renameSync
        fs.renameSync = (from, to) => {
          if (from === state && ${change === 'walkthrough'}) {
            fs.writeFileSync(${JSON.stringify(tour)}, 'Independent replay')
            save()
          } else if (from === state) fs.writeFileSync(state, ${JSON.stringify(JSON.stringify(change === 'new capture' ? expected : current) + ' ')})
          return rename(from, to)
        }
        const execute = children.execFileSync
        children.execFileSync = (file, args, options) => {
          if (${change === 'startup'} && args[1] === ${JSON.stringify(replay + '/site/index.html')}) save()
          return execute(file, args, options)
        }
        const request = http.request
        http.request = (url, options, receive) => request(url, options, response => {
          if (${change === 'confirmation'} && String(url).endsWith('/listener')) response.once('end', save)
          receive(response)
        })
        syncBuiltinESMExports()
      `)
      try {
        assert.throws(() => execFileSync(process.execPath, ['--import', pathToFileURL(replacement).href, cli, 'close', replay],
          { stdio: 'pipe' }), change === 'new capture' ? /digest mismatch/ : change === 'walkthrough' ? /review changed.*walkthrough/i : /review changed/i)
        assert.deepEqual(read(state), expected)
        if (change === 'walkthrough') assert.equal(fs.readFileSync(tour, 'utf8'), 'Independent replay')
        if (change === 'new capture') {
          assert.deepEqual(fs.readFileSync(published), other)
          const replayFile = run('status', replay).walkthrough
          assert.equal(replayFile, replay + '/site/walkthrough.html')
          const steps = JSON.parse(fs.readFileSync(replayFile, 'utf8').split('id="pages">')[1].split('</script>')[0])
          assert.deepEqual(steps.filter(step => step.kind === 'Prototype').map(step => step.image), [screen.sha256, newHash])
        }
        await checkRevision(expected)
        await artifact.waitForFunction(key => JSON.parse(document.querySelector('#payload').textContent).key === key,
          expected.key, { timeout: 6500 })
        assert.equal(page.url(), review.url)
        assert.equal(await draft.inputValue(), 'Keep this draft')
        assert.deepEqual(run('status', replay).listener, active.listener)
      } finally {
        if (change === 'walkthrough') fs.writeFileSync(tour, originalTour)
        if (change === 'new capture') fs.writeFileSync(published, newImage)
      }
    }
    const restored = read(state)
    await button('Sticky notes').click()
    const dialog = frame.locator('dialog[open]')
    await dialog.getByLabel('Sticky note').fill('Confirm delivery')
    await dialog.getByRole('button', { name: /^Add sticky ·/ }).click()
    const saving = page.waitForResponse(r => r.url().endsWith('/brief') && r.request().method() === 'POST')
    await dialog.getByRole('button', { name: 'Save draft' }).click()
    const response = await saving
    assert.equal(response.request().postDataJSON().key, restored.key)
    assert.equal(response.status(), 200)
    assert.ok(read(state).notes.some(note => note.text === 'Confirm delivery'))
    assert.equal(await draft.inputValue(), 'Keep this draft')
    const round = read(state).rounds.length + 1
    fs.writeFileSync(replay + '/feedback-' + round + '.json',
      JSON.stringify([{ uid: 'restored', tag: 'layout-warnings', prompt: 'Layout' }]), { flag: 'wx' })
    let processed
    for (let n = 0; n < 60; n++) {
      try {
        const saved = read(state)
        if (saved.rounds.length === round && !saved.receipt) {
          processed = saved
          break
        }
      } catch (error) {
        if (error.code !== 'ENOENT') throw error
      }
      await delay(50)
    }
    processed ??= read(state)
    assert.equal(processed.rounds.length, round)
    assert.equal(processed.rounds[round - 1].summary, 'Layout diagnostics stay in the local workshop.')
    assert.equal(processed.receipt, undefined)
    assert.deepEqual(run('status', replay).listener, active.listener)
    const prior = read(state)
    const next = { ...prior, key: crypto.randomUUID() }
    fs.writeFileSync(replacement, `
      import fs from 'node:fs'
      const rename = fs.renameSync
      fs.renameSync = (from, to) => {
        if (from === ${JSON.stringify(state)}) {
          fs.unlinkSync(${JSON.stringify(capture)})
          fs.writeFileSync(from, ${JSON.stringify(JSON.stringify(next))})
        }
        return rename(from, to)
      }
    `)
    fs.renameSync(source, source + '.held')
    try {
      assert.throws(() => execFileSync(process.execPath, ['--import', pathToFileURL(replacement).href, cli, 'close', replay],
        { stdio: 'pipe' }), /review changed/i)
      assert.deepEqual(read(state), next)
      assert.deepEqual(fs.readFileSync(capture), fs.readFileSync(temp + '/c.png'))
      assert.deepEqual(read(replay + '/site/snapshot.json').restoredRevision,
        { from: prior.key, to: next.key, sequence: prior.sequence })
      await checkRevision(next)
      assert.deepEqual(run('status', replay).listener, active.listener)
      assert.equal(run('open', replay).url, review.url)
    } finally {
      fs.renameSync(source + '.held', source)
      run('pause', replay)
    }
    fs.unlinkSync(source)
    run('close', replay)
    assert.equal(read(state).ended, true)
    assert.deepEqual(fs.readFileSync(capture), fs.readFileSync(temp + '/c.png'))
  } finally {
    if (fs.existsSync(replay + '/state.json')) run('close', replay)
  }
  const original = fs.readFileSync(dataFile)
  fs.writeFileSync(dataFile, '{}')
  assert.throws(() => run('open', temp + '/altered', bundle + '/design.json'), /Evidence digest mismatch/)
  fs.writeFileSync(dataFile, original)
  fs.copyFileSync(temp + '/b.png', bundle + '/references/' + hash + '.png')
  assert.throws(() => run('open', temp + '/corrupt', bundle + '/design.json'), /digest mismatch/)
  console.log('Snapshot binding, refresh, discard, export, browser reload and tamper checks passed.')
} finally {
  await browser.close()
  for (const folder of [brief, dir, temp + '/offline']) if (fs.existsSync(folder + '/state.json')) run('close', folder)
  fs.rmSync(temp, { recursive: true, force: true })
}
