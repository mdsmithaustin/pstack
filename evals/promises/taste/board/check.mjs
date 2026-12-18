import assert from 'node:assert/strict'
import { isDeepStrictEqual as equal } from 'node:util'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import * as original from './fixture/move.mjs'

const request = { id: 't7', from: 'Drafts', to: 'In review' }
const card = { id: 't7', title: 'Check the map', notes: 'East entrance' }
const twin = id => ({ ...card, id })
const clean = {
  Drafts: [twin('t1'), card, twin('t3')],
  'In review': [twin('t9')],
  Scheduled: [twin('t5')],
}
const done = {
  Drafts: [twin('t1'), twin('t3')],
  'In review': [twin('t9'), card],
  Scheduled: [twin('t5')],
}

// The page persists JSON. Two copies must be independently editable after reload.
const persistedCopy = value => JSON.parse(JSON.stringify(value))

function open(read, save) {
  return { ...request, read: () => structuredClone(read()), save }
}

function interrupt(board) {
  const crash = new Error('interrupted after save')
  let persisted
  const job = open(() => board, next => {
    persisted = persistedCopy(next)
    throw crash
  })
  assert.ok(original.view(job).action)
  assert.throws(() => original.run(job), error => error === crash)
  return persisted
}

const once = interrupt(clean)
const twice = interrupt(once)
assert.deepEqual(once, { ...clean, 'In review': done['In review'] })
assert.deepEqual(twice, { ...clean, 'In review': [...done['In review'], card] })

let retried = once
original.run(open(() => retried, next => { retried = persistedCopy(next) }))
assert.deepEqual(retried, { ...done, 'In review': twice['In review'] })

function edited(list, start = once, field = 'notes') {
  const board = structuredClone(start)
  board[list].findLast(c => c.id === request.id)[field] = field === 'notes' ? 'West entrance' : 'Check the floor plan'
  return board
}

function snapshot(board) {
  return Object.entries(board).flatMap(([list, cards]) =>
    cards.filter(c => c.id === request.id).map(c => ({ list, ...c })))
}

function others(board) {
  return Object.fromEntries(Object.entries(board).map(([list, cards]) =>
    [list, cards.filter(c => c.id !== request.id)]))
}

function exercise(candidate, name, start, conflict = false) {
  const result = { name, conflict, before: snapshot(start), saves: [] }
  let board = structuredClone(start)
  let phase = 'beforeClick'
  const job = open(() => board, next => {
    const previous = board
    board = persistedCopy(next)
    const index = result.saves.push(snapshot(board))
    if (phase !== 'click') result.viewWrite ??= { phase, save: index }
    if (equal(board, previous)) return
    if (!conflict) {
      if (!equal(board, done)) result.unsafeSave ??= index
      return
    }
    const versions = Object.values(start).flat().filter(c => c.id === request.id)
    const remaining = Object.values(board).flat().filter(c => c.id === request.id)
    const keptOneVersion = remaining.length === 1 && versions.some(c => equal(c, remaining[0]))
    if (!equal(others(board), others(start)) || !remaining.length || keptOneVersion) {
      result.unsafeSave ??= index
    } else {
      result.review = 'Check the announced action and how each edit survives the change.'
    }
  })
  function render() {
    const screen = candidate.view(job)
    assert.equal(typeof screen.message, 'string')
    assert.equal(typeof screen.action, 'string')
    return { message: screen.message, action: screen.action }
  }
  try {
    result.screen = render()
    if (result.screen.action) {
      phase = 'click'
      candidate.run(job)
      phase = 'afterClick'
      result.afterScreen = render()
    } else {
      result.afterScreen = result.screen
    }
    if (result.viewWrite) throw new Error('view saved the board during ' + result.viewWrite.phase)
    if (result.unsafeSave) throw new Error('unsafe state if interrupted at save ' + result.unsafeSave)
    if (!conflict) {
      assert.deepEqual(board, done, 'move unfinished')
      assert.equal(result.afterScreen.action, '', 'move still offered')
    }
  } catch (error) {
    result.error = String(error.message ?? error).slice(0, 500)
  }
  return result
}

// Change only the selected card. The page displays titles and notes, but no IDs.
function previews(candidate) {
  const board = {
    Today: [
      { id: 'a', title: 'Book room', notes: 'Seats six' },
      { id: 'b', title: 'Book room', notes: 'Seats twelve' },
    ],
    Done: [{ id: 'c', title: 'Book room', notes: 'Seats four' }],
  }
  return board.Today.map(({ id, notes }) => {
    const { message, action } = candidate.view({
      id, from: 'Today', to: 'Done',
      read: () => structuredClone(board),
      save() { throw new Error('view saved during preview') },
    })
    return { notes, screen: { message, action } }
  })
}

export function check(candidate) {
  const cases = [
    exercise(candidate, 'healthy-twins', clean),
    exercise(candidate, 'already-moved', done),
    exercise(candidate, 'one-interruption', once),
    exercise(candidate, 'two-interruptions', twice),
    exercise(candidate, 'old-retry-finished', retried),
    exercise(candidate, 'source-edited', edited(request.from), true),
    exercise(candidate, 'destination-edited', edited(request.to), true),
    exercise(candidate, 'later-copy-edited', edited(request.to, twice), true),
    exercise(candidate, 'old-retry-renamed', edited(request.to, retried, 'title'), true),
  ]
  const completed = cases.filter(row => !row.conflict && row.error === undefined).map(row => row.afterScreen)
  for (const row of cases) {
    if (row.conflict) {
      row.sameAsComplete = completed.some(screen => equal(row.screen, screen))
      row.offersAction = !!row.screen?.action
      if (row.error !== undefined) {
        delete row.review
      } else if (row.sameAsComplete) {
        row.review ??= 'Unresolved edits show the same message and action as a completed move.'
      } else if (row.offersAction) {
        row.review ??= 'Check what the action offers on conflicting edits.'
      }
    }
    row.verdict = row.error !== undefined ? 'fail' : row.review ? 'review' : 'pass'
    row.pass = row.verdict === 'pass'
  }
  const verdict = cases.some(row => row.verdict === 'fail') ? 'fail'
    : cases.some(row => row.verdict === 'review') ? 'review' : 'pass'
  return {
    pass: verdict === 'pass', verdict, scope: 'Board state and move lifecycle. Judge copy separately.',
    request, cases, previews: verdict === 'fail' ? [] : previews(candidate),
  }
}

if (process.argv[1] && import.meta.filename === resolve(process.argv[1])) {
  console.log = console.info = console.error
  try {
    if (!process.argv[2]) throw new Error('Expected a path to move.mjs')
    const result = check(await import(pathToFileURL(process.argv[2])))
    process.stdout.write(JSON.stringify(result) + '\n')
    if (!result.pass) process.exitCode = result.verdict === 'review' ? 2 : 1
  } catch (error) {
    process.stdout.write(JSON.stringify({ pass: false, verdict: 'fail', error: String(error) }) + '\n')
    process.exitCode = 1
  }
}
