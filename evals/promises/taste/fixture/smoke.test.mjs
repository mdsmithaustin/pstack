import assert from 'node:assert/strict'
import test from 'node:test'
import { run, view } from './export.mjs'

test('a new export finishes without an interruption', () => {
  const job = {
    orders: ['A', 'B', 'B'], batchSize: 2, checkpoint: 0, output: [],
    append(rows) { this.output.push(...rows) },
    save(count) { this.checkpoint = count },
  }
  assert.equal(view(job).action, 'Export orders')
  run(job)
  assert.deepEqual(job.output, job.orders)
  assert.deepEqual(view(job), {message: 'Export complete.', action: ''})
})
