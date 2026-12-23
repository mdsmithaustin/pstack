import { withReview } from './fixture.mjs'
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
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
    let connections = 0
    await connected.routeWebSocket('**/events/**', socket => {
      connections++
      const server = socket.connectToServer()
      server.onMessage(message => {
        if (JSON.parse(message).type !== 'reload') socket.send(message)
      })
    })
    await connected.goto(first.url)
    const savedGraph = connected.frameLocator('#artifact').locator('.graph svg')
    await savedGraph.getByText('Recover').first().waitFor()
    const draft = connected.locator('#chatInput')
    await draft.fill('Unsent draft')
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
  } finally {
    await browser.close()
  }
})
