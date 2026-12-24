import fs from 'node:fs'
import { execFileSync, execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { chromium } from 'playwright'
import assert from 'node:assert/strict'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import os from 'node:os'
const fault = new URL('./publication-fault.mjs', import.meta.url).href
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
    JSON.parse((await promisify(execFile)(process.execPath, ['--import', fault, launcher, cmd, run, '12'])).stdout)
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
      const packet = run + '/request.json'
      const pendingDesign = run + '/pending.json'
      const newer = JSON.stringify({ key: 'another-request', feedback: [], design: { title: 'Another design' } })
      fs.writeFileSync(packet, newer)
      fs.writeFileSync(pendingDesign, JSON.stringify(JSON.parse(newer).design))
      const explained = respond('reply', item.key, [], 'Failure is unresolved.')
      assert.equal(fs.readFileSync(packet, 'utf8'), newer)
      assert.deepEqual(JSON.parse(fs.readFileSync(pendingDesign)), JSON.parse(newer).design)
      const pendingBytes = fs.readFileSync(pendingDesign)
      assert.equal(explained.key, kept.key)
      await p.locator('#chatLog').getByText('Failure is unresolved.', { exact: false }).first().waitFor()
      await p.getByText(/No active listener/).waitFor()
      const waitUntil = async (ok) => {
        for (let i = 0; i < 120; i++) {
          if (ok()) return
          await new Promise((r) => setTimeout(r, 50))
        }
        throw Error('No exchange update')
      }
      const waitForJson = (file, ready) => waitUntil(() => {
        let saved
        try {
          saved = JSON.parse(fs.readFileSync(file))
        } catch (error) {
          if (error.code === 'ENOENT') return false
          throw error
        }
        return ready(saved)
      })
      const blocked = run + '/site/snapshot.json.blocked'
      const conflict = assert.rejects(next('exchange'), /conflict.*request.json.*retry exchange/i)
      await send('Which action retries delivery?')
      await conflict
      assert.equal(fs.readFileSync(packet, 'utf8'), newer)
      const pending = call('status')
      assert.equal(pending.pending[0].prompt, 'Which action retries delivery?')
      assert.deepEqual(fs.readFileSync(pendingDesign), pendingBytes)
      assert.throws(() => call('exchange', '1'), /conflict.*request.json.*retry exchange/i)
      assert.equal(fs.readFileSync(packet, 'utf8'), newer)
      assert.deepEqual(fs.readFileSync(pendingDesign), pendingBytes)
      fs.unlinkSync(packet)
      assert.throws(() => call('exchange', '1'), /conflict.*pending.json.*retry exchange/i)
      assert.deepEqual(fs.readFileSync(pendingDesign), pendingBytes)
      assert.equal(fs.existsSync(packet), false)
      const conflicted = (cmd) => {
        const result = call(cmd)
        assert.equal(result.key, pending.key)
        assert.deepEqual(result.pending, pending.pending)
        assert.equal(result.design, undefined)
        assert.match(result.warning, /exchange conflict.*retry exchange/i)
      }
      for (const cmd of ['status', 'open', 'reopen']) conflicted(cmd)
      for (const invalid of ['{', 'not JSON', 'null']) {
        fs.writeFileSync(packet, invalid)
        fs.writeFileSync(pendingDesign, invalid)
        const saved = fs.readFileSync(run + '/state.json')
        conflicted('status')
        assert.deepEqual(fs.readFileSync(run + '/state.json'), saved)
        assert.throws(() => call('exchange', '1'), /conflict.*request.json.*retry exchange/i)
        assert.equal(fs.readFileSync(packet, 'utf8'), invalid)
        fs.unlinkSync(packet)
        assert.throws(() => call('exchange', '1'), /conflict.*pending.json.*retry exchange/i)
        assert.equal(fs.readFileSync(pendingDesign, 'utf8'), invalid)
      }
      fs.unlinkSync(pendingDesign)
      fs.writeFileSync(packet, '{')
      for (const cmd of ['status', 'open', 'reopen']) conflicted(cmd)
      assert.equal(fs.existsSync(pendingDesign), false)
      assert.equal(fs.readFileSync(packet, 'utf8'), '{')
      fs.unlinkSync(packet)
      for (const cmd of ['status', 'open', 'reopen']) {
        const missing = call(cmd)
        assert.match(missing.warning, /missing pending.json.*retry exchange/i)
        assert.equal(missing.design, undefined)
        assert.equal(fs.existsSync(pendingDesign), false)
      }
      assert.equal(call('next', '1').design, pendingDesign)
      assert.equal(call('status').warning, undefined)
      assert.equal(fs.existsSync(packet), false)
      fs.unlinkSync(pendingDesign)
      const interruptedExchange = next('exchange')
      await waitUntil(() => fs.existsSync(packet))
      const validPacket = fs.readFileSync(packet)
      fs.writeFileSync(packet, '{')
      await assert.rejects(interruptedExchange, /conflict.*request.json.*retry exchange/i)
      assert.equal(fs.readFileSync(packet, 'utf8'), '{')
      const validDesign = fs.readFileSync(pendingDesign)
      for (const other of ['{', newer]) {
        fs.writeFileSync(packet, other)
        const saved = fs.readFileSync(run + '/state.json')
        for (const cmd of ['status', 'open', 'reopen']) {
          const result = call(cmd)
          assert.equal(result.key, pending.key)
          assert.deepEqual(result.pending, pending.pending)
          assert.equal(result.design, pendingDesign)
          assert.match(result.warning, /exchange conflict.*request.json.*retry exchange/i)
          if (cmd === 'status') assert.deepEqual(fs.readFileSync(run + '/state.json'), saved)
          assert.equal(fs.readFileSync(packet, 'utf8'), other)
          assert.deepEqual(fs.readFileSync(pendingDesign), validDesign)
        }
      }
      fs.writeFileSync(packet, validPacket)
      const firstExchange = next('exchange')
      await waitUntil(() => fs.existsSync(run + '/session.lock'))
      const firstPacket = JSON.parse(fs.readFileSync(packet))
      assert.equal(firstPacket.key, pending.key)
      assert.equal(call('status').design, pendingDesign)
      assert.equal(call('status').warning, undefined)
      assert.equal(firstPacket.feedback[0].prompt, 'Which action retries delivery?')
      fs.mkdirSync(blocked)
      try {
        const stem = run + '/exchange-' + firstPacket.key
        fs.writeFileSync(stem + '.tmp', JSON.stringify({ key: firstPacket.key, changes: [], reply: 'Use Retry.' }))
        fs.renameSync(stem + '.tmp', stem + '.json')
        await assert.rejects(firstExchange, /review was saved.*finish publishing/i)
      } finally {
        fs.rmdirSync(blocked)
      }
      assert.ok(call('status').replyPending)
      call('reopen')
      for (const name of [packet, pendingDesign]) assert.equal(fs.existsSync(name), false)
      const exchange = next('exchange')
      await p.locator('#chatLog').getByText('Use Retry.', { exact: false }).first().waitFor()
      await send('Please rename Retry to Resend')
      await waitUntil(() => fs.existsSync(packet))
      const { key, feedback } = JSON.parse(fs.readFileSync(packet))
      assert.notEqual(key, firstPacket.key)
      assert.equal(feedback[0].prompt, 'Please rename Retry to Resend')
      assert.notEqual(key, item.key)
      const path = run + '/exchange-' + key
      const submit = (changes) => {
        fs.writeFileSync(path + '.tmp', JSON.stringify({ key, reply: 'Renamed Retry.', changes }))
        fs.renameSync(path + '.tmp', path + '.json')
      }
      submit([['/bogus', 1]])
      await waitForJson(packet, saved => saved.error)
      assert.ok(fs.existsSync(path + '.rejected.json'))
      assert.ok(fs.existsSync(pendingDesign))
      submit([
        ['/edges/0/action', 'Resend'],
        ['/edges/1/action', 'Resend'],
        ['/cases/0/steps/0/action', 'Resend'],
      ])
      assert.equal((await exchange).proposal, true)
      await f.locator('.graph svg').getByText('Resend').first().waitFor()
      assert.equal(fs.existsSync(packet), false)
      assert.equal(fs.existsSync(pendingDesign), false)
      assert.ok(fs.existsSync(path + '.rejected.json'))
      const calls = run + '/calls'
      fs.writeFileSync(
        run + '/codex',
        `#!/usr/bin/env node
const fs=require('node:fs')
const input=JSON.parse(fs.readFileSync(0,'utf8').trim().split('\\n').at(-1))
fs.appendFileSync(${JSON.stringify(calls)},JSON.stringify(input)+'\\n')
const action = input.feedback[0].prompt.match(/^Use (Resend now|Resend later)$/)?.[1]
console.log(JSON.stringify(action
 ? {changes:['/edges/0/action','/edges/1/action','/cases/0/steps/0/action'].map(path=>[path, action]),reply:action}
 : input.feedback[0].prompt.startsWith('Invalid')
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
      const pageFile = run + '/site/index.html'
      const draftInput = p.locator('#chatInput')
      await draftInput.fill('Unsent draft')
      for (const [command, action] of [['open', 'Resend now'], ['reopen', 'Resend later']]) {
        const revision = call('status').key
        const page = fs.readFileSync(pageFile, 'utf8')
        assert.match(page, /<html [^>]*data-lavish-live-reload-root>/)
        fs.writeFileSync(pageFile, page.replace(' data-lavish-live-reload-root', ''))
        const reused = call(command)
        assert.equal(reused.url, info.url)
        assert.equal(reused.key, revision)
        assert.deepEqual(reused.listener, listener)
        assert.match(fs.readFileSync(pageFile, 'utf8'), /<html [^>]*data-lavish-live-reload-root>/)
        await f.locator('html[data-lavish-live-reload-root]').waitFor()
        await f.locator('.graph svg').getByText('Resend').first().waitFor()
        assert.equal(await draftInput.inputValue(), 'Unsent draft')
        const graph = f.locator('.graph svg')
        assert.equal(await graph.getByText(action, { exact: true }).count(), 0)
        const response = await p.request.post(info.url.replace('/session/', '/api/') + '/prompts', {
          headers: { origin: new URL(info.url).origin },
          data: { prompts: [{ uid: command, tag: 'message', prompt: 'Use ' + action }] },
        })
        assert.ok(response.ok())
        await graph.getByText(action, { exact: true }).first().waitFor()
        assert.equal(p.url(), info.url)
        assert.deepEqual(call('status').listener, listener)
        assert.equal(await draftInput.inputValue(), 'Unsent draft')
      }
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
      const deliveries = run + '/deliveries'
      const block = run + '/block'
      const attempts = run + '/attempts'
      const posts = run + '/posts'
      const tried = () => fs.readFileSync(attempts, 'utf8').trim().split('\n').filter(Boolean).map(line => JSON.parse(line))
      const faultListener = pathToFileURL(run + '/listener-fault.mjs')
      fs.writeFileSync(faultListener, `
        import fs from 'node:fs'
        import path from 'node:path'
        import children from 'node:child_process'
        import http from 'node:http'
        import { syncBuiltinESMExports } from 'node:module'
        const fork = children.fork
        children.fork = (file, args, options) => fork(file, args, {
          ...options, execArgv: [...options.execArgv, '--import', import.meta.url],
        })
        const request = http.request
        http.request = (url, ...args) => {
          if (String(url).endsWith('/agent-reply')) fs.appendFileSync(${JSON.stringify(posts)}, 'P')
          return request(url, ...args)
        }
        syncBuiltinESMExports()
        const listener = !!process.send
        const record = ${JSON.stringify(run + '/listener.json')}
        const replacement = ${JSON.stringify(run + '/replacement.json')}
        const { openSync, renameSync, futimesSync } = fs
        let step
        function replace(at) {
          if (step !== at) return
          renameSync(replacement, record)
          step = undefined
        }
        fs.openSync = (name, ...args) => {
          if (listener && typeof name === 'string' && name.endsWith('.json.new') &&
              path.basename(name).startsWith('feedback-') && fs.existsSync(replacement)) {
            step = fs.readFileSync(replacement + '.step', 'utf8')
            process.once('exit', () => fs.rmdirSync(name))
            replace('feedback')
          }
          if (listener && name === record + '.new' && fs.existsSync(name))
            fs.writeFileSync(${JSON.stringify(run + '/warning-attempt')}, 'attempted')
          const fd = openSync(name, ...args)
          if (name === record + '.new') replace('warning')
          return fd
        }
        fs.renameSync = (from, to) => {
          if (from === record && fs.existsSync(${JSON.stringify(run + '/pause')})) replace('release')
          return renameSync(from, to)
        }
        fs.futimesSync = (fd, ...args) => {
          replace('renew')
          return futimesSync(fd, ...args)
        }
        const link = fs.linkSync
        fs.linkSync = (from, to) => {
          if (listener && from === record + '.new') {
            replace('install')
            const interrupted = ${JSON.stringify(run + '/interrupt-warning')}
            if (fs.existsSync(interrupted)) {
              fs.mkdirSync(to)
              try {
                return link(from, to)
              } finally {
                fs.rmdirSync(to)
                fs.writeFileSync(interrupted, fs.readFileSync(record))
              }
            }
          }
          const block = ${JSON.stringify(block)}
          if (listener && path.basename(to) === 'current' && fs.existsSync(block)) {
            const { receipt, followUp } = JSON.parse(fs.readFileSync(from))
            const mode = fs.readFileSync(block, 'utf8')
            if (mode === 'continuation' ? followUp?.kind === 'review' : receipt || mode === 'all') {
              fs.appendFileSync(${JSON.stringify(attempts)}, JSON.stringify(receipt || 'pending') + '\\n')
              fs.mkdirSync(to)
              try {
                return link(from, to)
              } finally {
                fs.rmdirSync(to)
              }
            }
          }
          return link(from, to)
        }
      `)
      function installHarness(harness, privateFeedback) {
        const multi = harness === 'hermes'
        fs.writeFileSync(run + '/' + harness, `#!/usr/bin/env node
const assert = require('node:assert/strict')
const input = require('node:fs').readFileSync(0, 'utf8')
const messages = JSON.parse(input.trim().split('\\n').at(-1)).feedback.map(item => item.prompt.split('\\n\\nCanvas focus:')[0])
assert.equal(messages.length, 1)
const [message] = messages
require('node:fs').appendFileSync(${JSON.stringify(deliveries)}, JSON.stringify(messages) + '\\n')
const privateMessage = ${privateFeedback}
if (privateMessage) {
  assert.ok(input.includes('Private feedback for ${harness}'))
  assert.equal(message, 'Private feedback for ${harness}')
} else assert.match(message, /^(First submission|Second submission [0-9]+)$/)
assert.ok(!process.argv.join(' ').includes('Private feedback'))
assert.equal(process.env.UNRELATED_SECRET, undefined)
assert.equal(process.env.GROK_HOME, ${multi ? 'undefined' : JSON.stringify(env.GROK_HOME)})
assert.equal(process.env.XAI_API_KEY, ${multi ? 'undefined' : "'grok-only'"})
assert.equal(process.env.TEST_API_KEY, ${multi ? "'selected-provider'" : 'undefined'})
console.log(JSON.stringify({changes: [], reply: privateMessage ? 'Private transport checked for ${harness}' : 'Received ' + message}))
`, { mode: 0o700 })
      }
      for (const harness of ['hermes', 'grok']) {
        call('pause')
        const multi = harness === 'hermes'
        installHarness(harness, true)
        if (!multi) env.NODE_OPTIONS = '--import=' + faultListener.href
        call('open', '--harness', harness, '--model', 'test', ...(multi ? ['--provider', 'test'] : []))
        delete env.NODE_OPTIONS
        await send('Private feedback for ' + harness)
        await p.locator('#chatLog').getByText('Private transport checked for ' + harness).first().waitFor()
      }
      installHarness('grok', false)
      const stateFile = run + '/state.json'
      const state = () => JSON.parse(fs.readFileSync(stateFile))
      const waitForState = ready => waitForJson(stateFile, ready)
      const live = call('status').listener
      const expected = [['Private feedback for hermes'], ['Private feedback for grok']]
      async function waitForPoll() {
        const health = new URL('/health', info.url)
        const signal = AbortSignal.timeout(6500)
        while (!(await (await fetch(health, { signal })).json()).listeners.length) await p.waitForTimeout(50)
      }
      for (const direct of [false, true]) {
        if (direct) {
          if (!await button('Queue keep proposal').isVisible()) await button('Review proposal').click()
          await button('Queue keep proposal').click()
        }
        await waitForPoll()
        const count = state().rounds.length
        const target = direct ? run + '/site/snapshot.json' : stateFile
        const original = fs.readFileSync(target)
        const savedState = fs.readFileSync(stateFile)
        if (direct) fs.appendFileSync(stateFile, ' ')
        fs.appendFileSync(target, ' ')
        if (direct) await p.locator('#send').click()
        else await send('First submission')
        const feedback = run + '/feedback-' + (count + 1) + '.json'
        await waitUntil(() => fs.existsSync(feedback) && !fs.existsSync(run + '/session.lock'))
        const firstBatch = fs.readFileSync(feedback)
        const message = bytes => JSON.parse(bytes)[0].prompt.split('\n\nCanvas focus:')[0]
        const second = 'Second submission ' + count
        await send(second)
        await p.locator('#chatLog').getByText(second, { exact: false }).first().waitFor()
        assert.throws(() => call('close'), /pending feedback/i)
        assert.throws(() => call('open'), /review changed/i)
        assert.deepEqual(fs.readFileSync(target), Buffer.concat([original, Buffer.from(' ')]))
        assert.deepEqual(fs.readFileSync(feedback), firstBatch)
        assert.equal(state().rounds.length, count)
        assert.deepEqual(call('status').listener, live)
        if (direct) {
          assert.deepEqual(fs.readFileSync(stateFile), Buffer.concat([savedState, Buffer.from(' ')]))
          fs.writeFileSync(stateFile, savedState)
          assert.throws(() => call('open'), /review changed/i)
        }
        fs.writeFileSync(target, original)
        fs.writeFileSync(attempts, '')
        fs.writeFileSync(block, 'all')
        assert.deepEqual(call('open').listener, live)
        await waitUntil(() => tried().length >= 2)
        assert.equal(state().rounds.length, count)
        assert.deepEqual(call('status').listener, live)
        assert.deepEqual(fs.readFileSync(feedback), firstBatch)
        if (!direct) {
          assert.ok(tried().every(value => value === 'pending'))
          fs.writeFileSync(pendingDesign + '.new', 'Independent temporary file')
          fs.writeFileSync(block, 'reply')
          await waitForState(saved => saved.pending)
          const pendingStamp = fs.statSync(run + '/listener.json').mtimeMs
          await waitUntil(() => fs.statSync(run + '/listener.json').mtimeMs > pendingStamp)
          assert.deepEqual(call('status').listener, live)
          assert.equal(fs.readFileSync(pendingDesign + '.new', 'utf8'), 'Independent temporary file')
          fs.writeFileSync(packet, '{')
          fs.unlinkSync(pendingDesign + '.new')
          const stamp = fs.statSync(run + '/listener.json').mtimeMs
          await waitUntil(() => fs.statSync(run + '/listener.json').mtimeMs > stamp)
          assert.deepEqual(call('status').listener, live)
          assert.match(call('status').warning, /conflict.*request.json/i)
          assert.equal(fs.readFileSync(packet, 'utf8'), '{')
          fs.writeFileSync(pendingDesign, JSON.stringify(state().pending.model, null, 2))
          for (const cmd of ['status', 'open', 'reopen']) {
            const stalled = call(cmd)
            assert.deepEqual(stalled.listener, live)
            assert.equal(stalled.design, pendingDesign)
            assert.match(stalled.warning, /conflict.*request.json.*retry exchange/i)
          }
          fs.unlinkSync(packet)
          await waitUntil(() => tried().filter(value => value !== 'pending').length >= 2)
          assert.ok(tried().filter(value => value !== 'pending').every(value => value.startsWith('Received First submission')))
          fs.writeFileSync(packet, 'null')
          fs.writeFileSync(pendingDesign, '{')
        }
        fs.unlinkSync(block)
        if (!direct) {
          await waitForState(saved => saved.rounds.length === count + 1 && !saved.receipt)
          assert.equal(state().rounds[count].summary, 'Received First submission')
          assert.equal(fs.readFileSync(packet, 'utf8'), 'null')
          assert.equal(fs.readFileSync(pendingDesign, 'utf8'), '{')
          assert.deepEqual(call('status').listener, live)
          fs.unlinkSync(pendingDesign)
          fs.unlinkSync(packet)
        }
        await waitForState(saved => saved.rounds.length === count + 2 && !saved.receipt)
        assert.deepEqual(fs.readFileSync(feedback), firstBatch)
        assert.equal(message(fs.readFileSync(run + '/feedback-' + (count + 2) + '.json')), second)
        assert.deepEqual(call('status').listener, live)
        if (direct) assert.equal(state().rounds[count].decision, 'keep')
        else assert.equal(message(firstBatch), 'First submission')
        const submitted = direct ? [second] : ['First submission', second]
        for (const text of submitted) {
          expected.push([text])
          await p.locator('#chatLog').getByText('Received ' + text, { exact: false }).first().waitFor()
        }
        assert.deepEqual(state().rounds.slice(-submitted.length).map(r => r.summary), submitted.map(text => 'Received ' + text))
        assert.deepEqual(fs.readFileSync(deliveries, 'utf8').trim().split('\n').map(line => JSON.parse(line)), expected)
      }
      const unsaved = run + '/feedback-' + (state().rounds.length + 1) + '.json'
      await waitForPoll()
      fs.mkdirSync(unsaved + '.new')
      await send('Feedback without a saved copy')
      const record = run + '/listener.json'
      const warningFiles = () => fs.readdirSync(run).filter(name => name.startsWith('listener.json.warning-'))
      await waitUntil(() => call('status').listener.warning)
      const stalled = call('status').listener
      assert.equal(stalled.pid, live.pid)
      assert.match(stalled.warning, /pause DIR.*could not save polled feedback.*check the conversation.*resend missing feedback/i)
      assert.equal(fs.existsSync(unsaved), false)
      call('pause')
      assert.deepEqual(warningFiles(), [])
      fs.rmdirSync(unsaved + '.new')
      env.NODE_OPTIONS = '--import=' + faultListener.href
      const blockedListener = call('open', '--harness', 'grok', '--model', 'test').listener
      delete env.NODE_OPTIONS
      fs.mkdirSync(record + '.new')
      await waitForPoll()
      fs.mkdirSync(unsaved + '.new')
      await send('Feedback while warnings cannot be saved')
      await waitUntil(() => fs.existsSync(run + '/warning-attempt'))
      const stamp = fs.statSync(record).mtimeMs
      await waitUntil(() => fs.statSync(record).mtimeMs > stamp)
      assert.deepEqual(call('status').listener, blockedListener)
      assert.equal(fs.existsSync(unsaved), false)
      assert.equal(call('pause').listener, null)
      fs.rmdirSync(record + '.new')
      fs.rmdirSync(unsaved + '.new')
      env.NODE_OPTIONS = '--import=' + faultListener.href
      const interruptedListener = call('open', '--harness', 'grok', '--model', 'test').listener
      delete env.NODE_OPTIONS
      await waitForPoll()
      const interrupted = run + '/interrupt-warning'
      const owner = fs.statSync(record)
      fs.writeFileSync(interrupted, '')
      fs.mkdirSync(unsaved + '.new')
      await send('Feedback during warning installation')
      await waitUntil(() => fs.statSync(interrupted).size > 0)
      assert.deepEqual(fs.readFileSync(interrupted), fs.readFileSync(record))
      assert.equal(fs.statSync(record).ino, owner.ino)
      await waitUntil(() => fs.statSync(record).mtimeMs > owner.mtimeMs)
      assert.deepEqual(call('status').listener, interruptedListener)
      assert.equal(call('close').listener, null)
      assert.deepEqual(warningFiles(), [])
      fs.unlinkSync(interrupted)
      fs.rmdirSync(unsaved + '.new')
      call('reopen')
      for (const step of ['feedback', 'warning', 'install', 'renew', 'release']) {
        env.NODE_OPTIONS = '--import=' + faultListener.href
        call('open', '--harness', 'grok', '--model', 'test')
        delete env.NODE_OPTIONS
        await waitForPoll()
        const replacement = JSON.stringify({ pid: process.pid })
        fs.writeFileSync(run + '/replacement.json.step', step)
        fs.writeFileSync(run + '/replacement.json', replacement, { flag: 'wx' })
        const original = fs.statSync(run + '/replacement.json')
        fs.mkdirSync(unsaved + '.new')
        try {
          await send('Feedback during listener replacement')
          if (step === 'release') {
            await waitUntil(() => call('status').listener.warning)
            fs.writeFileSync(run + '/pause', String(JSON.parse(fs.readFileSync(record)).pid))
          }
          await waitUntil(() => !fs.existsSync(unsaved + '.new'))
          assert.equal(fs.readFileSync(record, 'utf8'), replacement)
          assert.equal(fs.statSync(record).ino, original.ino)
          assert.equal(fs.statSync(record).mtimeMs, original.mtimeMs)
          assert.deepEqual(call('status').listener, JSON.parse(replacement))
          assert.deepEqual(warningFiles(), [])
          assert.equal(fs.existsSync(unsaved), false)
        } finally {
          if (fs.existsSync(record) && fs.readFileSync(record, 'utf8') === replacement) fs.unlinkSync(record)
        }
      }
      const count = state().rounds.length
      const answers = { key: state().key, command: 'answers', answers: [0], picked: ['Q1'], review: true }
      const batch = run + '/feedback-' + (count + 1) + '.json'
      const prompt = 'Workshop / Answers\n\nContext data:\n' + JSON.stringify(answers)
      fs.writeFileSync(batch, JSON.stringify([{ uid: 'answer', tag: 'button', prompt }]))
      fs.writeFileSync(run + '/grok', `#!/usr/bin/env node
require('node:fs').readFileSync(0)
require('node:fs').appendFileSync(${JSON.stringify(deliveries)}, 'review')
console.log(JSON.stringify({kind:'review', summary:'Review complete.'}))
`)
      for (const file of [deliveries, posts, attempts]) fs.writeFileSync(file, '')
      fs.writeFileSync(block, 'continuation')
      env.NODE_OPTIONS = '--import=' + faultListener.href
      const reviewing = call('open', '--harness', 'grok', '--model', 'test').listener
      delete env.NODE_OPTIONS
      await waitUntil(() => tried().length >= 2)
      assert.ok(tried().every(text => text === 'Review complete.'))
      assert.equal(state().followUp.kind, 'pending')
      assert.equal(state().rounds.length, count + 1)
      assert.equal(JSON.parse(fs.readFileSync(batch))[0].prompt, prompt)
      assert.equal(fs.existsSync(run + '/feedback-' + (count + 2) + '.json'), false)
      assert.deepEqual(call('status').listener, reviewing)
      assert.equal(fs.readFileSync(posts, 'utf8'), 'P')
      fs.unlinkSync(block)
      await waitForState(saved => saved.followUp.kind === 'review' && !saved.receipt)
      assert.equal(state().rounds.at(-1).followUp.summary, 'Review complete.')
      assert.equal(fs.readFileSync(deliveries, 'utf8'), 'review')
      assert.equal(fs.readFileSync(posts, 'utf8'), 'PP')
      assert.deepEqual(call('status').listener, reviewing)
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
