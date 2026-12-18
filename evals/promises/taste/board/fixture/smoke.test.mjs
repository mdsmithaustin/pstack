import assert from 'node:assert/strict'
import test from 'node:test'
import { run, view } from './move.mjs'

test('move a card to Done', () => {
  const card = { id: 'a', title: 'Book room', notes: 'Seats six' }
  let board = { Today: [card], Done: [] }
  const job = {
    id: 'a', from: 'Today', to: 'Done',
    read() { return structuredClone(board) },
    save(next) { board = structuredClone(next) },
  }
  assert.ok(view(job).action)
  run(job)
  assert.deepEqual(board, { Today: [], Done: [card] })
  assert.equal(view(job).action, '')
})
