import { withReview } from './fixture.mjs'
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { chromium } from 'playwright'

const scripts = path.resolve(import.meta.dirname, '../../skills/workshop/scripts')
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-refresh-'))
const run = (cmd, ...args) => JSON.parse(execFileSync(process.execPath, [scripts + '/workshop.mjs', cmd, dir, ...args]))
const first = run('open', scripts + '/workshop/example.json')
await withReview(dir, dir, first.url, () => run('close'), async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME })
  try {
    const page = await browser.newPage()
    page.setDefaultTimeout(6500)
    let missReload = false
    let disconnected = false
    await page.routeWebSocket('**/events/**', socket => {
      const server = socket.connectToServer()
      server.onMessage(message => {
        if (!missReload) return socket.send(message)
        const { type } = JSON.parse(message)
        if (type === 'agent-reply') return
        if (type !== 'reload') return socket.send(message)
        if (disconnected) return
        disconnected = true
        void socket.close()
        void server.close()
      })
    })
    await page.goto(first.url)
    const graph = page.frameLocator('#artifact').locator('.graph svg')
    await graph.getByText('Retry').first().waitFor()
    const chat = page.locator('#chatInput')
    await chat.fill('Unsent draft')
    for (const action of ['Resend', 'Retry', 'Resend', 'Reconnect', 'Recover']) {
      const { key, url } = run('open')
      assert.equal(url, first.url)
      missReload = action === 'Reconnect' || action === 'Recover'
      disconnected = false
      let unavailable = false
      if (action === 'Recover') {
        await page.route('**/snapshot.json', route => {
          if (!disconnected || unavailable) return route.continue()
          unavailable = true
          return route.fulfill({ status: 503 })
        })
      }
      const changes = ['/edges/0/action', '/edges/1/action', '/cases/0/steps/0/action'].map(p => [p, action])
      fs.writeFileSync(dir + '/edit.json', JSON.stringify({ key, changes, reply: 'Rename to ' + action }))
      assert.equal(run('revise', dir + '/edit.json').proposal, true)
      if (missReload) {
        await page.waitForResponse(response => response.url().endsWith('/snapshot.json') && disconnected && response.ok())
        assert.equal(page.url(), first.url)
      }
      await graph.getByText(action).first().waitFor()
      if (action === 'Recover') assert.ok(unavailable)
      assert.equal(await chat.inputValue(), 'Unsent draft')
      console.log('Live graph shows', action, 'and kept the unsent draft.')
    }

    await page.close()
    const connected = await browser.newPage()
    connected.setDefaultTimeout(6500)
    let reload
    let connections = 0
    let suppressReload = true
    await connected.routeWebSocket('**/events/**', socket => {
      connections++
      reload = () => socket.send(JSON.stringify({ type: 'reload' }))
      const server = socket.connectToServer()
      server.onMessage(message => {
        if (!suppressReload || JSON.parse(message).type !== 'reload') socket.send(message)
      })
    })
    await connected.goto(first.url)
    const savedGraph = connected.frameLocator('#artifact').locator('.graph svg')
    await savedGraph.getByText('Recover').first().waitFor()
    const frame = connected.frameLocator('#artifact')
    const payload = frame.locator('#payload')
    const initial = JSON.parse(await payload.textContent())
    const artifact = await (await payload.elementHandle()).ownerFrame()
    const draft = connected.locator('#chatInput')
    await draft.fill('Unsent draft')
    const injected = connected.waitForResponse(response => response.url().endsWith('/snapshot.json') && response.status() === 200)
    await connected.route('**/snapshot.json', route => route.fulfill({
      json: { ...initial, key: 'foreign', workspace: 'other', sequence: Number.MAX_SAFE_INTEGER },
    }), { times: 1 })
    reload()
    assert.equal((await (await injected).json()).workspace, 'other')
    const { key, url } = run('open')
    assert.equal(url, first.url)
    const changes = ['/edges/0/action', '/edges/1/action', '/cases/0/steps/0/action'].map(p => [p, 'Reissue'])
    fs.writeFileSync(dir + '/edit.json', JSON.stringify({ key, changes, reply: 'Rename to Reissue' }))
    assert.equal(run('revise', dir + '/edit.json').proposal, true)
    await Promise.all([
      connected.locator('#chatLog').getByText('Rename to Reissue').first().waitFor(),
      savedGraph.getByText('Reissue').first().waitFor(),
    ])
    assert.equal(connections, 1)
    assert.equal(connected.url(), first.url)
    assert.equal(await draft.inputValue(), 'Unsent draft')
    console.log('Live graph shows Reissue without a reload event or reconnect and kept the unsent draft.')
    suppressReload = false
    const stateFile = path.join(dir, 'state.json')
    async function restoreAfterClose(missing) {
      const before = JSON.parse(fs.readFileSync(stateFile))
      assert.ok(before.sequence > initial.sequence)
      assert.equal(before.workspace, initial.workspace)
      const restoredKey = crypto.randomUUID()
      const edit = pathToFileURL(path.join(dir, 'edit-on-close.mjs'))
      fs.writeFileSync(edit, `
        import fs from 'node:fs'
        const rename = fs.renameSync
        const file = ${JSON.stringify(stateFile)}
        fs.renameSync = (from, to) => {
          if (from === file || from === file + '.new') {
            const state = JSON.parse(fs.readFileSync(file))
            fs.writeFileSync(file + '.other', JSON.stringify({ ...state, key: ${JSON.stringify(restoredKey)} }))
            rename(file + '.other', file)
          }
          return rename(from, to)
        }
      `)
      if (missing) {
        fs.unlinkSync(dir + '/site/index.html')
        fs.unlinkSync(dir + '/site/snapshot.json')
      }
      assert.throws(() => execFileSync(process.execPath, ['--import', edit.href, scripts + '/workshop.mjs', 'close', dir],
        { stdio: 'pipe', timeout: 15000 }), error => error.status === 1 && /review changed.*retry/i.test(error.stderr))
      const snapshot = JSON.parse(fs.readFileSync(dir + '/site/snapshot.json'))
      assert.equal(snapshot.workspace, before.workspace)
      assert.equal(snapshot.key, restoredKey)
      assert.equal(snapshot.sequence, before.sequence)
      assert.deepEqual(snapshot.restoredRevision, { from: before.key, to: restoredKey, sequence: before.sequence })
      try {
        await artifact.waitForFunction(key => JSON.parse(document.querySelector('#payload').textContent).key === key, restoredKey)
      } finally {
        assert.equal(connected.url(), first.url)
        assert.equal(await draft.inputValue(), 'Unsent draft')
      }
      await connected.evaluate(async saved => {
        const frame = document.querySelector('#artifact').contentWindow
        for (const change of [
          { key: 'older', sequence: saved.sequence - 1 },
          { key: saved.restoredRevision.from, restoredRevision: undefined },
          { key: 'other', workspace: 'unrelated', restoredRevision: { from: saved.key, to: 'other', sequence: saved.sequence } },
          { key: 'foreign', workspace: 'unrelated', sequence: saved.sequence + 1 },
        ]) frame.postMessage({ type: 'workshop-update', snapshot: { ...saved, ...change } }, location.origin)
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
      }, snapshot)
      assert.deepEqual(JSON.parse(await payload.textContent()), snapshot)
      await savedGraph.getByText('Reissue').first().waitFor()
      return restoredKey
    }
    await restoreAfterClose(false)
    const restoredKey = await restoreAfterClose(true)
    await frame.getByRole('button', { name: 'Sticky notes', exact: true }).first().click()
    const dialog = frame.locator('dialog[open]')
    await dialog.getByLabel('Sticky note').fill('Check the restored proposal')
    await dialog.getByRole('button', { name: /^Add sticky ·/ }).click()
    const [saved] = await Promise.all([
      connected.waitForResponse(response => response.url().endsWith('/brief'), { timeout: 15000 }),
      dialog.getByRole('button', { name: 'Save draft' }).click(),
    ])
    assert.equal(saved.request().postDataJSON().key, restoredKey)
    assert.equal(saved.status(), 200)
    assert.ok(JSON.parse(fs.readFileSync(stateFile)).notes.some(note => note.text === 'Check the restored proposal'))
    assert.equal(connected.url(), first.url)
    assert.equal(await draft.inputValue(), 'Unsent draft')
    console.log('Restored the visible proposal after failed close and saved a note with the restored key.')
  } finally {
    await browser.close()
  }
})
