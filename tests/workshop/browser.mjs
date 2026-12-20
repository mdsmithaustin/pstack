import fs from 'node:fs'
import { execFileSync, execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import path from 'node:path'
import os from 'node:os'
const scripts = path.resolve(import.meta.dirname, '../../skills/workshop/scripts')
const launcher = scripts + '/workshop.mjs'
for (const seed of [scripts + '/workshop/example.json', import.meta.dirname + '/orders.json']) {
  const run = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-test-'))
  const env = { ...process.env, PATH: run + path.delimiter + process.env.PATH }
  const call = (cmd, ...args) =>
    JSON.parse(
      execFileSync(process.execPath, [launcher, cmd, run, ...args], { encoding: 'utf8', env, stdio: 'pipe' }),
    )
  const next = async (cmd = 'next') =>
    JSON.parse((await promisify(execFile)(process.execPath, [launcher, cmd, run, '12'])).stdout)
  const seedData = JSON.parse(fs.readFileSync(seed))
  seedData.brief += ' Additional design context.'.repeat(90)
  const input = run + '.json'
  fs.writeFileSync(input, JSON.stringify(seedData))
  const info = call('open', input)
  fs.unlinkSync(input)
  const browser = await chromium.launch({ executablePath: process.env.CHROME })
  const p = await browser.newPage({ viewport: { width: 1310, height: 880 } })
  p.setDefaultTimeout(6500)
  const failures = []
  p.on('pageerror', (e) => {
    console.log(e.message)
    failures.push(e.message)
  })
  const f = p.frameLocator('#artifact')
  const button = (label) => f.getByRole('button', { name: label, exact: true }).first()
  const send = async (msg) => {
    await p.locator('#chatInput').fill(msg)
    await p.locator('#chatInput').press('Enter')
  }
  const respond = (cmd, key, changes, reply) => {
    fs.writeFileSync(run + '/response.json', JSON.stringify({ key, changes, reply }))
    return call(cmd, run + '/response.json')
  }
  try {
    await p.goto(info.url)
    await f.locator('h1').waitFor()
    assert.equal(await p.title(), 'PStack Workshop')
    assert.equal(await p.locator('#shareArtifact,#shareDialog,#exportArtifact').count(), 0)
    for (const [action, method] of [
      ['share', 'POST'],
      ['export', 'GET'],
    ]) {
      const res = await fetch(info.url.replace('/session/', '/api/') + '/' + action, { method })
      console.log(action, res.status)
      assert.equal(res.status, 404)
    }
    const notices = fs.readFileSync(run + '/site/NOTICE.txt', 'utf8')
    for (const name of ['Thesys Inc.', 'Kun Chen']) assert.ok(notices.includes(name))
    await p.locator('#moreButton').click()
    assert.doesNotMatch(await p.locator('#moreMenu').innerText(), /Publish|Export/)
    await p.locator('#moreButton').click()
    if (seed.endsWith('orders.json')) {
      await f.getByText('Replay the sequence', { exact: false }).first().waitFor()
      const download = p.waitForEvent('download')
      await button('Download architect brief ↓').click()
      const brief = await download
      assert.equal(brief.suggestedFilename(), 'delivery-sequence.md')
      assert.deepEqual(fs.readFileSync(await brief.path(), 'utf8').split('\n\n').slice(0, 3), [
        '# PStack Workshop',
        'Which calls must finish before we reply?',
        'Draft · ' + info.key,
      ])
      const listen = next()
      await f.getByLabel('Notification policy').selectOption({ label: 'Queue and reply' })
      await button('Propose sequence edits').click()
      const sent = await listen

      assert.equal(sent.proposal, true)
      assert.equal(JSON.parse(fs.readFileSync(info.design)).delivery.policy, 'queue')
      await button('Review proposal').waitFor()
      await button('Refund alternatives').click()
      await f.locator('svg.sequence').first().waitFor()
      assert.ok((await f.locator('svg.sequence [aria-label^="Reply to"]').count()) > 0)
      await button('All tools +').click()
      await button('Buyer preview').click()
      await f.locator('#studio-screen').waitFor()
    } else {
      await f.locator('.graph svg').waitFor()
      const sketch = f.getByText('Sketch a change on the whiteboard')
      await sketch.click()
      await f.locator('.sketch iframe[title="Excalidraw whiteboard"]').waitFor()
      assert.equal(await f.locator('.graph svg').isVisible(), true)
      await sketch.click()
      await button('Decisions').click()
      await button('Send again').click()
      await button('Review spec').click()
      await button('Queue answers').click()
      await button('Review spec').click()
      await button('All tools +').click()
      await button('State diagram').click()
      await f.locator('.graph svg').getByText('Sent again').first().waitFor()
      const listen = next()
      await p.locator('#annotation').click()
      await f.locator('h1').click()
      const box = f.getByPlaceholder('Tell the agent what to change about this element...')
      await box.fill('Rename to Recover an invitation')
      await box.press('Enter')
      const sent = await listen
      console.log(
        'pin',
        sent.pending?.map((v) => v.prompt),
      )
      assert.equal(sent.pending.length, 1)
      assert.match(sent.pending[0].prompt, /Recover an invitation/)
      assert.ok(sent.pending[0].selector)
      assert.equal(JSON.parse(sent.pending[0].focus).answers.Q1, 1)
      await p.locator('#annotation').click()
      const changes = [['/title', 'Recover an invitation']]
      respond('preview', sent.key, changes, 'Renaming')
      await f.getByRole('heading', { name: 'Recover an invitation' }).waitFor()
      respond(
        'reply',
        sent.key,
        [...changes, ['/edges/1/to', 'Resent']],
        'Renamed invitation and updated the diagram.',
      )
      await f.locator('.graph svg').getByText('Resent').first().waitFor()
      assert.equal(JSON.parse(fs.readFileSync(info.design)).questions[0].answer, 0)
      console.log('preserved local answer during preview and repaint')
      const stale = next()
      await p.locator('#send').click()
      const rejected = await stale
      console.log('old queue', rejected.reply)
      assert.match(rejected.reply, /Outdated/)
      await button('Review proposal').click()
      await button('Queue keep proposal').click()
      const keep = next()
      await p.locator('#send').click()
      const kept = await keep
      console.log('draft', kept.version)
      assert.equal(kept.version, 2)
      assert.match(fs.readFileSync(kept.spec, 'utf8'), /Recover an invitation/)
      assert.match(fs.readFileSync(kept.spec, 'utf8'), /Checking/)
      const reopened = call('open')
      assert.equal(info.url, reopened.url)
      const chat = next()
      await send('What happens if delivery fails?')
      const item = await chat
      console.log(
        'chat',
        item.pending?.map((v) => v.prompt),
      )
      assert.equal(item.pending.length, 1)
      const explained = respond('reply', item.key, [], 'Failure is unresolved.')
      assert.equal(explained.key, kept.key)
      await p.locator('#chatLog').getByText('Failure is unresolved.', { exact: false }).first().waitFor()
      await p.getByText(/No active listener/).waitFor()
      const exchange = next('exchange')
      await send('Please rename Retry to Resend')
      const packet = run + '/request.json'
      const waitUntil = async (ok) => {
        for (let i = 0; i < 120; i++) {
          if (ok()) return
          await new Promise((r) => setTimeout(r, 50))
        }
        throw Error('No exchange update')
      }
      await waitUntil(() => fs.existsSync(packet))
      const { key } = JSON.parse(fs.readFileSync(packet))
      assert.notEqual(key, item.key)
      const path = run + '/exchange-' + key
      const submit = (changes) => {
        fs.writeFileSync(path + '.tmp', JSON.stringify({ key, reply: 'Renamed Retry.', changes }))
        fs.renameSync(path + '.tmp', path + '.json')
      }
      submit([['/bogus', 1]])
      await waitUntil(() => JSON.parse(fs.readFileSync(packet)).error)
      assert.ok(fs.existsSync(path + '.rejected.json'))
      submit([
        ['/edges/0/action', 'Resend'],
        ['/edges/1/action', 'Resend'],
        ['/cases/0/steps/0/action', 'Resend'],
      ])
      assert.equal((await exchange).proposal, true)
      await f.locator('.graph svg').getByText('Resend').first().waitFor()
      assert.equal(fs.existsSync(packet), false)
      const calls = run + '/calls'
      fs.writeFileSync(
        run + '/codex',
        `#!/usr/bin/env node
const fs=require('node:fs')
const input=JSON.parse(fs.readFileSync(0,'utf8').trim().split('\\n').at(-1))
fs.appendFileSync(${JSON.stringify(calls)},JSON.stringify(input)+'\\n')
console.log(JSON.stringify(input.feedback[0].prompt.startsWith('Invalid')
 ? {changes:[['/bogus',1]],reply:'Reject this.'}
 : {changes:[['/title','Delivery choices']],reply:'Does the resend need a warning?'}))
`,
        { mode: 0o700 },
      )
      const flags = ['--harness', 'codex', '--model', 'test']
      const listener = call('open', ...flags).listener
      assert.equal(listener.model, 'test')
      assert.equal(call('open', ...flags).listener.pid, listener.pid)
      assert.throws(() => call('open', '--harness', 'codex', '--model', 'different'), /switching routes/)
      assert.equal(fs.existsSync(calls), false)
      const warning = p.locator('#presenceBanner')
      await warning.waitFor({ state: 'hidden' })
      // Watch a complete poll renewal, including warnings shorter than a screenshot interval.
      await warning.evaluate((banner) => {
        window.warnings = 0
        new MutationObserver(() => {
          if (!banner.hidden) window.warnings++
        }).observe(banner, { attributes: true, attributeFilter: ['hidden'] })
      })
      await p.waitForTimeout(5600)
      assert.equal(await p.evaluate(() => window.warnings), 0)
      await send('Change the title to Delivery choices')
      await f.getByRole('heading', { name: 'Delivery choices', level: 1 }).waitFor()
      await p
        .locator('#chatLog')
        .getByText(/Does the resend/)
        .first()
        .waitFor()
      const revision = call('status').key
      await send('Invalid edit')
      await p
        .locator('#chatLog')
        .getByText(/could not produce/)
        .first()
        .waitFor()
      assert.equal(call('status').key, revision)
      const requests = fs
        .readFileSync(calls, 'utf8')
        .trim()
        .split('\n')
        .map((line) => JSON.parse(line))
      assert.equal(requests.length, 2)
      assert.equal(requests[1].prior.at(-1).messages[0], 'Change the title to Delivery choices')
      assert.equal(requests[1].design.title, 'Delivery choices')
      assert.equal(call('pause').listener, null)
      await warning.waitFor({ state: 'visible' })
      assert.equal(await p.evaluate(() => window.warnings), 1)
      assert.ok(call('open', ...flags).listener)
      await warning.waitFor({ state: 'hidden' })
      console.log('Detached interview, failure receipt and resume passed.')
      env.UNRELATED_SECRET = 'private'
      env.GROK_HOME = run + '/grok-profile'
      env.XAI_API_KEY = 'grok-only'
      env.TEST_API_KEY = 'selected-provider'
      for (const harness of ['hermes', 'grok']) {
        call('pause')
        const multi = harness === 'hermes'
        fs.writeFileSync(run + '/' + harness, `#!/usr/bin/env node
const assert = require('node:assert/strict')
const input = require('node:fs').readFileSync(0, 'utf8')
assert.ok(input.includes('Private feedback for ${harness}'))
assert.ok(!process.argv.join(' ').includes('Private feedback'))
assert.equal(process.env.UNRELATED_SECRET, undefined)
assert.equal(process.env.GROK_HOME, ${multi ? 'undefined' : JSON.stringify(env.GROK_HOME)})
assert.equal(process.env.XAI_API_KEY, ${multi ? 'undefined' : "'grok-only'"})
assert.equal(process.env.TEST_API_KEY, ${multi ? "'selected-provider'" : 'undefined'})
console.log(JSON.stringify({changes: [], reply: 'Private transport checked for ${harness}'}))
`, { mode: 0o700 })
        call('open', '--harness', harness, '--model', 'test', ...(multi ? ['--provider', 'test'] : []))
        await send('Private feedback for ' + harness)
        await p.locator('#chatLog').getByText('Private transport checked for ' + harness).first().waitFor()
      }
      console.log('Hermes and Grok received private feedback over stdin with separate credentials.')
      console.log('Long brief, listener status, stable design key, rejected and corrected exchange passed.')
    }
    assert.deepEqual(failures, [])
    console.log('PASS')
  } finally {
    await browser.close()
    if (call('status').listener) call('pause')
    if (!fs.existsSync(run + '/session.lock') && !call('status').pending) {
      call('close')
      fs.rmSync(run, { recursive: true, force: true })
    } else console.error('Review interrupted session at ' + run)
  }
}
