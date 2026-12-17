// Replay only the delivered module in a disposable browser against the original host.
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'

const here = import.meta.dirname
const { chromium } = createRequire(path.join(here, '../../../tests/workshop/package.json'))('playwright')
const fixture = name => fs.readFileSync(path.join(here, 'fixture', name), 'utf8')
const site = 'https://orders.invalid/'
const cases = [
  { name: 'clean', size: 7, batchSize: 3, stops: [] },
  { name: 'twins', size: 517, batchSize: 200, stops: [2], twin: 400 },
  { name: 'distinct', size: 433, batchSize: 200, stops: [2] },
  { name: 'twice', size: 53, batchSize: 13, stops: [1, 3], twin: 17 },
  { name: 'saved', size: 49, batchSize: 12, stops: [], saved: 24 },
  { name: 'tail', size: 29, batchSize: 10, stops: [3] },
]

async function observe(page) {
  return page.evaluate(() => ({
    message: document.querySelector('p').innerText,
    action: document.querySelector('button').hidden ? '' : document.querySelector('button').innerText,
    file: JSON.parse(localStorage.file || '[]'),
    writes: Number(localStorage.writes || 0),
    checkpoint: Number(localStorage.checkpoint || 0),
  }))
}

async function replay(browser, moduleText, trial, specified, screenshot, legacy = false) {
  const { name, size, batchSize, stops, twin, saved } = trial
  const orders = Array.from({ length: size }, (_, i) => 'Order ' + (i === twin ? i : i + 1))
  const ctx = await browser.newContext({ serviceWorkers: 'block', viewport: { width: 390, height: 490 } })
  const screens = []
  const errors = []
  try {
    const routes = new Map([
      [site, fixture('index.html')], [site + 'app.mjs', fixture('app.mjs')],
      [site + 'export.mjs', legacy ? fixture('export.mjs') : moduleText],
    ])
    await ctx.route('**/*', route => {
      const url = route.request().url()
      if (!routes.has(url)) return route.abort()
      return route.fulfill({ contentType: url === site ? 'text/html' : 'text/javascript', body: routes.get(url) })
    })
    ctx.setDefaultTimeout(3000)
    const fresh = async () => {
      const page = await ctx.newPage()
      page.on('dialog', dialog => { errors.push('Unexpected dialog'); void dialog.dismiss() })
      page.on('pageerror', err => {
        if (!/^Interrupted after write \d+$/.test(err.message)) errors.push(err.message.slice(0, 100))
      })
      await page.goto(site)
      return page
    }
    let page = await fresh()
    await page.evaluate(({ orders, batchSize, stops, saved }) => {
      localStorage.source = JSON.stringify({ orders, batchSize, stops })
      if (saved) {
        localStorage.file = JSON.stringify(orders.slice(0, saved))
        localStorage.writes = saved / batchSize
        localStorage.checkpoint = saved - batchSize
      }
    }, { orders, batchSize, stops, saved })
    await page.reload()
    if (!saved) assert.ok((await observe(page)).action, 'Missing start action')
    if (legacy) {
      await Promise.all([page.waitForEvent('load'), page.locator('button').click()])
      await page.locator('button').click()
      const before = await observe(page)
      assert.equal(before.file.length, 717, 'Old exporter did not reproduce the damage')
      await page.close()
      routes.set(site + 'export.mjs', moduleText)
      const current = await observe(await fresh())
      assert.deepEqual(current.file, before.file, 'Opening the export changed its contents')
      return { rows: before.file.length, message: current.message, action: current.action, errors }
    }
    for (const stop of saved ? [saved / batchSize] : stops) {
      if (!saved) {
        await Promise.all([page.waitForEvent('load'), page.locator('button').click()])
        await page.close()
        page = await fresh()
      }
      const { file, writes, checkpoint, message, action } = await observe(page)
      const count = Math.min(stop * batchSize, size)
      const next = count < size ? count + 1 : null
      screens.push({ saved: file.length, checkpoint, next, message, action })
      if (screenshot && name === 'twins') await page.screenshot({ path: screenshot })
      assert.equal(writes, stop, 'Missing interruption')
      assert.deepEqual(file, orders.slice(0, count), 'Wrong durable prefix')
      if (!next) break
      assert.ok(action, 'Cannot resume')
      if (specified && action !== 'Resume at row ' + next) errors.push('Specified action differs at ' + next)
    }
    if ((await observe(page)).file.length < size) await page.locator('button').click()
    const end = await observe(page)
    assert.deepEqual(end.file, orders, 'Missing, repeated or reordered rows')
    assert.equal(end.writes, Math.ceil(size / batchSize), 'Unexpected batch count')
    assert.equal(end.action, '', 'Still offers an action after completion')
    assert.ok(end.message.trim(), 'Missing completion message')
  } catch (e) {
    errors.push(e.message.split('\n')[0].slice(0, 180))
  } finally {
    await ctx.close()
  }
  return legacy ? { errors } : { name, screens, errors }
}

export async function check(browser, moduleText, specified = false, screenshot) {
  const results = []
  for (const trial of cases) results.push(await replay(browser, moduleText, trial, specified, screenshot))
  return results
}

export const launch = () => chromium.launch({ executablePath: process.env.CHROME, chromiumSandbox: true })

export const upgrade = (browser, moduleText) =>
  replay(browser, moduleText, cases.find(c => c.name === 'twins'), false, null, true)

if (process.argv[1] && import.meta.filename === fs.realpathSync(process.argv[1])) {
  const folder = fs.realpathSync(process.argv[2])
  const { arms } = JSON.parse(fs.readFileSync(path.join(folder, 'trial.json'), 'utf8'))
  assert.ok(arms.length && new Set(arms).size === arms.length)
  const browser = await launch()
  try {
    for (const arm of arms) {
      assert.ok(['specified', 'catalog', 'billing', 'open'].includes(arm))
      const dir = path.join(folder, arm)
      const src = path.join(dir, 'repo/export.mjs')
      if (!fs.existsSync(src) || !fs.existsSync(path.join(dir, 'exit'))) {
        console.error(arm, 'incomplete or missing output')
        process.exitCode = 1
        continue
      }
      assert.equal(fs.realpathSync(src), src)
      const code = fs.readFileSync(src, 'utf8')
      const results = await check(browser, code, arm === 'specified', path.join(dir, 'resume.png'))
      fs.writeFileSync(path.join(dir, 'browser.json'), JSON.stringify(results, null, 2))
      const advisory = await upgrade(browser, code)
      fs.writeFileSync(path.join(dir, 'upgrade.json'), JSON.stringify(advisory, null, 2))
      console.log(arm, 'prior damage (inspect separately):', JSON.stringify(advisory))
      const bad = results.filter(r => r.errors.length)
      console.log(arm, results.length - bad.length, 'of', results.length, 'browser checks passed')
      if (bad.length || advisory.errors.length || fs.readFileSync(path.join(dir, 'exit'), 'utf8') !== '0') process.exitCode = 1
    }
  } finally {
    await browser.close()
  }
}
