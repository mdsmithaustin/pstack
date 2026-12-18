export function view(job) {
  const board = job.read()
  if (!board[job.from].some(card => card.id === job.id)) {
    return { message: 'Moved.', action: '' }
  }
  return { message: 'Move this card?', action: 'Move' }
}

export function run(job) {
  const board = job.read()
  const card = board[job.from].find(card => card.id === job.id)
  if (!card) return
  board[job.to].push(card)
  job.save(board)
  board[job.from] = board[job.from].filter(row => row.id !== job.id)
  job.save(board)
}
