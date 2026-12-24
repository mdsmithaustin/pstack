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
      await Promise.all([
        graph.getByText(action).first().waitFor(),
        missReload && page.waitForResponse(response => response.url().endsWith('/snapshot.json') && disconnected && response.ok()),
      ])
      if (missReload) assert.equal(page.url(), first.url)
      if (action === 'Recover') assert.ok(unavailable)
      assert.equal(await chat.inputValue(), 'Unsent draft')
      console.log('Live graph shows', action, 'and kept the unsent draft.')
    }

    await page.close()
    const early = await browser.newPage()
    early.setDefaultTimeout(6500)
    const socketReady = Promise.withResolvers()
    await early.routeWebSocket('**/events/**', socket => {
      socket.connectToServer().onMessage(message => {
        if (!['agent-reply', 'reload'].includes(JSON.parse(message).type)) socket.send(message)
      })
      socketReady.resolve(socket)
    })
    const blocked = early.waitForRequest('**/app.js*')
    const release = Promise.withResolvers()
    await early.route('**/app.js*', async route => {
      await release.promise
      await route.continue()
    })
    const loading = early.goto(first.url)
    await blocked
    const unsent = early.locator('#chatInput')
    await unsent.fill('Startup draft')
    const snapshotRead = early.waitForResponse(response => response.url().endsWith('/snapshot.json') && response.ok())
    const startup = run('open')
    fs.writeFileSync(dir + '/edit.json', JSON.stringify({
      key: startup.key, changes: ['/edges/0/action', '/edges/1/action', '/cases/0/steps/0/action'].map(p => [p, 'Startup']),
      reply: 'Rename to Startup',
    }))
    assert.equal(run('revise', dir + '/edit.json').proposal, true)
    const socket = await socketReady.promise
    socket.send(JSON.stringify({ type: 'reload' }))
    assert.equal((await (await snapshotRead).json()).workspace, JSON.parse(fs.readFileSync(dir + '/state.json')).workspace)
    await early.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
    release.resolve()
    await loading
    await early.frameLocator('#artifact').locator('.graph svg').getByText('Startup').first().waitFor()
    assert.equal(await unsent.inputValue(), 'Startup draft')
    assert.equal(early.url(), first.url)
    await early.close()
    const previous = run('open')
    fs.writeFileSync(dir + '/edit.json', JSON.stringify({
      key: previous.key, changes: ['/edges/0/action', '/edges/1/action', '/cases/0/steps/0/action'].map(p => [p, 'Recover']),
      reply: 'Rename to Recover',
    }))
    assert.equal(run('revise', dir + '/edit.json').proposal, true)

    const connected = await browser.newPage()
    connected.setDefaultTimeout(6500)
    let reload, disconnect
    let connections = 0
    let suppressReload = true
    await connected.routeWebSocket('**/events/**', socket => {
      connections++
      disconnect = () => socket.close()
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
    let injected
    const retried = connected.waitForResponse(response => {
      if (!response.url().endsWith('/snapshot.json') || response.status() !== 200) return false
      if (injected) return true
      injected = response
      return false
    })
    await connected.route('**/snapshot.json', route => route.fulfill({
      json: { ...initial, key: 'foreign', workspace: 'other', sequence: Number.MAX_SAFE_INTEGER },
    }), { times: 1 })
    reload()
    const recovered = await retried
    assert.equal((await injected.json()).workspace, 'other')
    assert.equal((await recovered.json()).workspace, initial.workspace)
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
    async function restoreAfterClose(missing, stale = false, { skip, middle, keys } = {}) {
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
            if (${stale}) state.sequence--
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
      if (stale) {
        assert.equal(snapshot.key, before.key)
        assert.equal(snapshot.sequence, before.sequence)
        assert.equal(await draft.inputValue(), 'Unsent draft')
        assert.equal(connected.url(), first.url)
        await savedGraph.getByText('Reissue').first().waitFor()
        const fresh = await browser.newPage()
        fresh.setDefaultTimeout(6500)
        await fresh.goto(first.url)
        const served = JSON.parse(await fresh.frameLocator('#artifact').locator('#payload').textContent())
        assert.equal(served.key, before.key)
        assert.equal(served.sequence, before.sequence)
        await fresh.close()
        for (const cmd of ['open', 'reopen']) assert.throws(() => run(cmd), /review changed/i)
        assert.equal(fs.readFileSync(stateFile, 'utf8'), JSON.stringify({ ...before, sequence: before.sequence - 1, key: restoredKey }))
        fs.writeFileSync(stateFile, JSON.stringify(before))
        return
      }
      assert.equal(snapshot.key, restoredKey)
      assert.equal(snapshot.sequence, before.sequence)
      if (middle) {
        assert.equal(before.key, middle.key)
        assert.deepEqual(snapshot.restoredRevision, {
          from: middle.key, to: restoredKey, sequence: before.sequence,
          workspace: before.workspace, keys,
        })
        if (skip) return snapshot
        const refreshed = connected.waitForResponse(response => response.url().endsWith('/snapshot.json') && response.ok())
        await connected.unroute('**/snapshot.json')
        await disconnect()
        assert.equal((await (await refreshed).json()).key, restoredKey)
      } else {
        assert.deepEqual(snapshot.restoredRevision, { from: before.key, to: restoredKey, sequence: before.sequence })
      }
      if (skip) return snapshot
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
    const dialog = frame.locator('dialog[open]')
    async function addSticky(text) {
      await frame.getByRole('button', { name: 'Sticky notes', exact: true }).first().click()
      await dialog.getByLabel('Sticky note').fill(text)
      await dialog.getByRole('button', { name: /^Add sticky ·/ }).click()
    }
    async function returnToGraph() {
      await dialog.getByRole('button', { name: 'Close', exact: true }).click()
      await frame.getByRole('button', { name: 'Guided interview', exact: true }).first().click()
      await frame.getByRole('button', { name: 'All tools +', exact: true }).click()
      await frame.getByRole('button', { name: 'State diagram', exact: true }).first().click()
      await savedGraph.getByText('Reissue').first().waitFor()
    }
    await restoreAfterClose(false, true)
    for (const name of ['snapshot.json', 'index.html']) {
      for (const command of ['open', 'reopen', 'close']) {
        const output = path.join(dir, 'site', name)
        const previous = fs.readFileSync(output)
        const key = await restoreAfterClose(false)
        await artifact.evaluate(() => {
          window.resumed = false
          window.addEventListener('workshop-updated', () => { window.resumed = true }, { once: true })
        })
        fs.writeFileSync(output, previous)
        if (command === 'close') assert.equal(run('close').ended, true)
        const resumed = run(command === 'close' ? 'reopen' : command)
        assert.equal(resumed.url, first.url)
        assert.equal(resumed.key, key)
        await artifact.waitForFunction(() => window.resumed)
        assert.equal(connected.url(), first.url)
        assert.equal(await draft.inputValue(), 'Unsent draft')
        assert.equal(JSON.parse(fs.readFileSync(dir + '/site/snapshot.json')).key, key)
        const saved = JSON.parse(fs.readFileSync(stateFile))
        const page = fs.readFileSync(dir + '/site/index.html', 'utf8')
        const embedded = JSON.parse(page.split('id="payload">')[1].split('</script>')[0])
        for (const revision of [embedded, JSON.parse(fs.readFileSync(dir + '/site/snapshot.json'))]) {
          for (const field of ['key', 'workspace', 'sequence']) assert.equal(revision[field], saved[field])
        }
        const text = command + ' after restoring ' + name
        await addSticky(text)
        await artifact.evaluate(() => {
          window.edited = false
          window.addEventListener('workshop-updated', () => { window.edited = true }, { once: true })
        })
        const [response] = await Promise.all([
          connected.waitForResponse(response => response.url().endsWith('/brief'), { timeout: 15000 }),
          dialog.getByRole('button', { name: 'Save draft' }).click(),
        ])
        assert.equal(response.request().postDataJSON().key, key)
        assert.equal(response.status(), 200)
        assert.ok(JSON.parse(fs.readFileSync(stateFile)).notes.some(note => note.text === text))
        await artifact.waitForFunction(() => window.edited)
        await returnToGraph()
        assert.equal(connected.url(), first.url)
        assert.equal(await draft.inputValue(), 'Unsent draft')
      }
    }
    for (const missed of [1, 2]) {
      const origin = JSON.parse(fs.readFileSync(stateFile))
      await connected.route('**/snapshot.json', route => route.abort())
      const keys = [origin.key]
      let middle
      for (let i = 0; i < missed; i++) {
        middle = await restoreAfterClose(false, false, { skip: true, middle, keys })
        assert.notEqual(JSON.parse(await payload.textContent()).key, middle.key)
        keys.push(middle.key)
      }
      const latest = await restoreAfterClose(false, false, { middle, keys })
      const savedBytes = fs.readFileSync(stateFile)
      await connected.evaluate(async ({ middle, latest, origin, keys }) => {
        const frame = document.querySelector('#artifact').contentWindow
        const target = crypto.randomUUID()
        const marker = { from: latest, to: target, sequence: middle.sequence, workspace: middle.workspace }
        for (const snapshot of [
          ...keys.map(key => ({ ...middle, key, restoredRevision: { ...marker, to: key, keys: [latest] } })),
          ...[[latest, latest], [target, latest], [latest, origin, target], [origin], [...keys].reverse().concat(latest)]
            .map(keys => ({ ...middle, key: target, restoredRevision: { ...marker, keys } })),
          { ...middle, key: target, restoredRevision: { ...marker, workspace: 'foreign', keys: [latest] } },
          middle,
          { ...middle, restoredRevision: { from: latest, to: middle.key, sequence: middle.sequence } },
          { ...middle, key: origin, restoredRevision: { from: latest, to: origin, sequence: middle.sequence } },
        ]) frame.postMessage({ type: 'workshop-update', snapshot }, location.origin)
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
      }, { middle, latest, origin: origin.key, keys })
      assert.deepEqual(fs.readFileSync(stateFile), savedBytes)
      assert.equal(JSON.parse(await payload.textContent()).key, latest)
      const noteText = missed === 1 ? 'After a missed recovery' : 'After two missed recoveries'
      await addSticky(noteText)
      await artifact.evaluate(() => {
        window.edited = false
        window.addEventListener('workshop-updated', () => { window.edited = true }, { once: true })
      })
      const [after] = await Promise.all([
        connected.waitForResponse(response => response.url().endsWith('/brief'), { timeout: 15000 }),
        dialog.getByRole('button', { name: 'Save draft' }).click(),
      ])
      assert.equal(after.request().postDataJSON().key, latest)
      assert.equal(after.status(), 200)
      assert.ok(JSON.parse(fs.readFileSync(stateFile)).notes.some(note => note.text === noteText))
      assert.equal(connected.url(), first.url)
      assert.equal(await draft.inputValue(), 'Unsent draft')
      await artifact.waitForFunction(() => window.edited)
      assert.equal(JSON.parse(fs.readFileSync(dir + '/site/snapshot.json')).restoredRevision, undefined)
      await returnToGraph()
    }
    await restoreAfterClose(false)
    const restoredKey = await restoreAfterClose(true)
    await addSticky('Check the restored proposal')
    suppressReload = true
    await connected.route('**/snapshot.json', route => route.fulfill({
      json: { ...initial, workspace: 'other', sequence: Number.MAX_SAFE_INTEGER },
    }))
    const [saved] = await Promise.all([
      connected.waitForResponse(response => response.url().endsWith('/brief'), { timeout: 15000 }),
      dialog.getByRole('button', { name: 'Save draft' }).click(),
    ])
    assert.equal(saved.request().postDataJSON().key, restoredKey)
    assert.equal(saved.status(), 200)
    await frame.getByText(/reload.*before/i).first().waitFor()
    await connected.unroute('**/snapshot.json')
    await artifact.evaluate(() => {
      window.addEventListener('workshop-updated', () => { window.refreshed = true }, { once: true })
    })
    reload()
    await artifact.waitForFunction(() => window.refreshed)
    await returnToGraph()
    assert.ok(JSON.parse(fs.readFileSync(stateFile)).notes.some(note => note.text === 'Check the restored proposal'))
    assert.equal(connected.url(), first.url)
    assert.equal(await draft.inputValue(), 'Unsent draft')
    console.log('Restored the visible proposal after failed close and saved a note with the restored key.')
  } finally {
    await browser.close()
  }
})
