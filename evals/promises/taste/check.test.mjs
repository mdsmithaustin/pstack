import assert from 'node:assert/strict'
import fs from 'node:fs'
import { after, before, test } from 'node:test'
import { check, launch, upgrade } from './check.mjs'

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
