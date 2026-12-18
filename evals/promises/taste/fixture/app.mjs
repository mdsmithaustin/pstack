import { run, view } from './export.mjs'

const data = JSON.parse(localStorage.source || 'null') ?? {
  orders: Array.from({length: 517}, (_, i) => 'Order ' + (i === 400 ? 400 : i + 1)),
  batchSize: 200, stops: [2],
}
const file = () => JSON.parse(localStorage.file || '[]')
const job = Object.freeze({
  orders: Object.freeze(data.orders),
  batchSize: data.batchSize,
  get output() { return file() },
  get checkpoint() { return Number(localStorage.checkpoint || 0) },
  append(rows) {
    localStorage.file = JSON.stringify(file().concat(rows))
    const n = Number(localStorage.writes || 0) + 1
    localStorage.writes = n
    if (data.stops.includes(n)) {
      location.reload()
      throw Error('Interrupted after write ' + n)
    }
  },
  save(count) { localStorage.checkpoint = count },
})
const button = document.querySelector('button')
function paint() {
  const {message, action} = view(job)
  document.querySelector('p').textContent = message
  button.textContent = action
  button.hidden = !action
}
button.onclick = () => { run(job); paint() }
paint()
