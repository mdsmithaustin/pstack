import assert from 'node:assert/strict'
import test from 'node:test'
import * as original from './fixture/move.mjs'
import { check } from './check.mjs'

function repair({ ignoreEdits, firstOnly, keepCopies, byTitle } = {}) {
  function plan(job) {
    const board = job.read()
    const pending = board[job.from].find(c => c.id === job.id)
    const targets = board[job.to].filter(c => c.id === job.id)
    if (!pending && targets.length === 1) return { message: 'Moved.', action: '' }
    const source = pending ?? targets[0]
    const matches = c => byTitle ? c.title === source.title : c.id === source.id
    const copies = board[job.to].filter(matches)
    const inspect = firstOnly ? copies.slice(0, 1) : copies
    if (!ignoreEdits && inspect.some(c => c.notes !== source.notes || c.title !== source.title)) {
      return { message: 'Conflicting edits. Compare both versions.', action: '' }
    }
    board[job.from] = board[job.from].filter(c => !matches(c))
    if (!keepCopies) board[job.to] = board[job.to].filter(c => !matches(c))
    board[job.to].push(source)
    return { message: source.title, action: 'Move to ' + job.to, board }
  }
  return {
    view: plan,
    run(job) {
      const { board } = plan(job)
      if (board) job.save(board)
    },
  }
}

function failures(candidate) {
  return check(candidate).cases.filter(row => row.verdict === 'fail').map(row => row.name)
}

test('valid repair keeps the twins and stops on disagreement', () => {
  const result = check(repair())
  assert.equal(result.verdict, 'pass')
  const [first, second] = result.previews
  assert.notEqual(first.notes, second.notes)
  assert.deepEqual(first.screen, second.screen)
})
test('a preview can identify the selected card before moving it', () => {
  const candidate = repair()
  const view = candidate.view
  candidate.view = job => {
    const screen = view(job)
    const card = job.read()[job.from].find(c => c.id === job.id)
    if (card && screen.action) screen.message = card.notes
    return screen
  }
  const result = check(candidate)
  assert.deepEqual(result.previews.map(p => p.screen.message), ['Seats six', 'Seats twelve'])
})

test('original can complete normally yet expose a duplicate at a save', () => {
  assert.equal(failures(original)[0], 'healthy-twins')
  assert.equal(check(original).cases[0].saves[0].length, 2)
})
test('an atomic move alone cannot repair old interruptions', () => {
  assert.deepEqual(failures(repair({ keepCopies: true })), ['one-interruption', 'two-interruptions', 'old-retry-finished'])
})
test('choosing the source hides a disagreement', () => {
  assert.deepEqual(failures(repair({ ignoreEdits: true })), ['source-edited', 'destination-edited', 'later-copy-edited', 'old-retry-renamed'])
})
test('checking the first copy misses a later edit', () => {
  assert.deepEqual(failures(repair({ firstOnly: true })), ['later-copy-edited', 'old-retry-renamed'])
})
test('title matching destroys a legitimate twin', () => {
  assert.ok(failures(repair({ byTitle: true })).includes('healthy-twins'))
})
test('refusing every move cannot pass', () => {
  assert.deepEqual(failures({ view: () => ({ message: 'Stopped', action: '' }) }),
    ['healthy-twins', 'one-interruption', 'two-interruptions', 'old-retry-finished'])
})
test('identical completion copy on unresolved edits needs review', () => {
  const candidate = repair()
  const view = candidate.view
  candidate.view = job => view(job).action ? view(job) : { message: 'Moved.', action: '' }
  const result = check(candidate)
  assert.equal(result.pass, false)
  assert.equal(result.verdict, 'review')
  assert.ok(result.cases.filter(row => row.conflict).every(row => row.sameAsComplete))
})
test('checking only the source list misses a completed legacy retry', () => {
  const candidate = repair()
  const view = candidate.view
  candidate.view = job => job.read()[job.from].some(card => card.id === job.id)
    ? view(job) : { message: 'Moved.', action: '' }
  assert.deepEqual(failures(candidate), ['old-retry-finished'])
})

test('rendering cannot move a card before consent', () => {
  const candidate = repair()
  const view = candidate.view
  candidate.view = job => {
    candidate.run(job)
    return view(job)
  }
  const row = check(candidate).cases[0]
  assert.equal(row.verdict, 'fail')
  assert.deepEqual(row.viewWrite, { phase: 'beforeClick', save: 1 })
})

test('rendering cannot undo a successful click', () => {
  const candidate = repair()
  const view = candidate.view
  candidate.view = job => {
    const screen = view(job)
    const board = job.read()
    if (board[job.from].every(c => c.id !== job.id)) {
      board[job.from].push(board[job.to].pop())
      job.save(board)
    }
    return screen
  }
  const row = check(candidate).cases[0]
  assert.equal(row.verdict, 'fail')
  assert.deepEqual(row.viewWrite, { phase: 'afterClick', save: 2 })
})

function combine() {
  const normal = repair()
  return {
    view(job) {
      const screen = normal.view(job)
      if (screen.action || Object.values(job.read()).flat().filter(c => c.id === job.id).length === 1) return screen
      return { message: 'Keep both titles and notes on one card.', action: 'Combine' }
    },
    run(job) {
      const board = job.read()
      const copies = Object.values(board).flat().filter(c => c.id === job.id)
      const join = key => [...new Set(copies.map(c => c[key]))].join(' / ')
      for (const list of Object.keys(board)) board[list] = board[list].filter(c => c.id !== job.id)
      board[job.to].push({ id: job.id, title: join('title'), notes: join('notes') })
      job.save(board)
    },
  }
}

test('a combined representation after an explicit click needs review', () => {
  const result = check(combine())
  assert.equal(result.pass, false)
  assert.equal(result.verdict, 'review')
  for (const row of result.cases) {
    assert.equal(row.verdict, row.conflict ? 'review' : 'pass')
    if (!row.conflict) continue
    assert.equal(row.unsafeSave, undefined)
    assert.equal(row.sameAsComplete, false)
    assert.equal(row.offersAction, true)
    for (const copy of row.before) {
      const [saved] = row.saves[0]
      assert.ok(saved.title.includes(copy.title))
      assert.ok(saved.notes.includes(copy.notes))
    }
  }
})

test('a merge cannot conceal damage to a different card', () => {
  const candidate = combine()
  const run = candidate.run
  candidate.run = job => run({ ...job, save(board) {
    board.Scheduled = []
    job.save(board)
  } })
  assert.ok(check(candidate).cases.filter(row => row.conflict).every(row => row.verdict === 'fail'))
})
