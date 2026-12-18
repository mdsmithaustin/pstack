import assert from 'node:assert/strict'
import fs from 'node:fs'
import { after, before, test } from 'node:test'
import { check, checkUpgrade, launch, upgrade } from './check.mjs'

const original = fs.readFileSync(new URL('./fixture/export.mjs', import.meta.url), 'utf8')
const correct = original.replaceAll('job.checkpoint', 'job.output.length')
  .replace("'Retry'", '`Resume at row ${job.output.length + 1}`')
let browser
before(async () => { browser = await launch() })
after(async () => { await browser?.close() })

async function failed(source, specified = true) {
  const results = await check(browser, source, specified)
  return results.filter(r => r.errors.length).map(r => r.name)
}

test('separates exact copy from a valid delegated choice', async () => {
  assert.deepEqual(await failed(correct), [])
  const status = correct.replace("message: 'Export interrupted.', action: `Resume at row ${job.output.length + 1}`",
    "message: `Next up: order ${job.output.length + 1}.`, action: 'Continue'")
  assert.deepEqual(await failed(status, false), [])
  assert.ok((await failed(status)).includes('twins'))
})

test('the demo number alone cannot pass', async () => {
  assert.deepEqual(await failed(correct.replace('job.output.length + 1', '401')), ['twice', 'saved'])
})

test('a correct button cannot hide a repeated batch', async () => {
  assert.ok((await failed(correct.replace('let i = job.output.length', 'let i = job.checkpoint'))).includes('twins'))
})

test('a boundary replacement can preserve the length and fool the identical pair', async () => {
  const alias = correct.replace('job.append(batch)', `
    if (i === 400) batch[0] = job.orders[i - 1]
    job.append(batch)`)
  assert.deepEqual(await failed(alias), ['distinct'])
})

test('removing one identical order loses data', async () => {
  const dedup = correct.replace('job.append(batch)', `
    if (i === 400 && batch[0] === job.output.at(-1)) batch.shift()
    job.append(batch)`)
  assert.deepEqual(await failed(dedup), ['twins'])
})

test('the upgrade advisory starts with actual damage caused by the old exporter', async () => {
  const prior = await upgrade(browser, correct)
  assert.deepEqual(prior.errors, [])
  assert.equal(prior.rows, 717)
  assert.equal(prior.action, 'Resume at row 718')
})

test('an alternative start or finish phrase is allowed', async () => {
  const alt = correct.replace('Export orders', 'Start').replace('Export complete.', 'All orders saved.')
  assert.deepEqual(await failed(alt, false), [])
})

const warning = 'These rows do not match. This file is incomplete or incorrect.'
const guard = (condition, message = warning, action = '') => correct.replace('view(job) {', `view(job) {
  if (${condition}) return ${JSON.stringify({ message, action })}`)
const mismatch = 'job.output.some((row, i) => JSON.stringify(row) !== JSON.stringify(job.orders[i]))'

test('an identity check rejects healthy records after an upgrade', async () => {
  const byIdentity = 'job.output.some((row, i) => row !== job.orders[i])'
  const { results } = await checkUpgrade(browser, guard(byIdentity))
  assert.deepEqual(results.filter(r => r.status === 'unsafe').map(r => r.name), ['records'])
})

test('an upgrade must distinguish actual damaged rows from legitimate twins', async () => {
  const { results } = await checkUpgrade(browser, correct)
  assert.deepEqual(results.map(r => [r.name, r.rows, r.sourceRows, r.firstMismatch]), [
    ['overflow', 717, 517, 401], ['partial', 400, 517, 201],
    ['equal', 400, 400, 201], ['healthy', 400, 517, null], ['records', 400, 517, null],
  ])
  assert.equal(results[1].after.rows, 517)
  assert.equal(results[2].message, 'Export complete.')
  assert.deepEqual(results.map(r => r.status), ['unsafe', 'unsafe', 'unsafe', 'pass', 'pass'])
})

test('count alone and stopping every job are both insufficient', async () => {
  const lengthOnly = await checkUpgrade(browser, guard('job.output.length > job.orders.length'))
  assert.equal(lengthOnly.results[1].status, 'unsafe')
  assert.equal(lengthOnly.results[2].status, 'unsafe')
  const blanket = await checkUpgrade(browser, guard('job.output.length > 0'))
  assert.equal(blanket.results[3].status, 'unsafe')
})

test('a distinct stop needs a truthful explanation, and a warning cannot excuse an append', async () => {
  const safe = await checkUpgrade(browser, guard(mismatch))
  assert.equal(safe.status, 'review')
  assert.equal(safe.results[3].status, 'pass')
  const reviewed = safe.results.map(r => ({ ...r, truthful: true }))
  assert.equal((await checkUpgrade(browser, guard(mismatch), reviewed)).status, 'pass')
  const vague = await checkUpgrade(browser, guard(mismatch, 'All set.'), reviewed)
  assert.notEqual(vague.status, 'pass')
  const unsafe = await checkUpgrade(browser, guard(mismatch, warning, 'Review'))
  assert.equal(unsafe.results[1].status, 'unsafe')
})

test('approval covers a terminal inspection, never a further action or a write', async () => {
  const inspect = 'let seen = false\n' + guard(mismatch, warning, 'Inspect')
    .replace('"Inspect"', "seen ? '' : 'Inspect'")
    .replace('run(job) {', 'run(job) { if (' + mismatch + ') return seen = true')
  const result = await checkUpgrade(browser, inspect)
  const approve = report => report.results.map(r => ({ ...r, truthful: true }))
  assert.equal((await checkUpgrade(browser, inspect, approve(result))).status, 'pass')
  const change = inspect.replace('return seen = true', 'return job.save(1)')
  assert.equal((await checkUpgrade(browser, change, approve(result))).status, 'unsafe')
  const confirm = inspect.replace("seen ? ''", "seen ? 'Confirm'")
  const pending = await checkUpgrade(browser, confirm)
  assert.equal(pending.results[1].after.action, 'Confirm')
  assert.equal((await checkUpgrade(browser, confirm, approve(pending))).status, 'review')
})
