import path from 'node:path'
import { run } from './runtime/session.mjs'

process.umask(0o077)
const [command, ...args] = process.argv.slice(2)
try {
  if (args.length || !['open', 'close', 'reopen'].includes(command))
    throw Error('Use node workshop.mjs open, close or reopen.')
  const session = path.join(import.meta.dirname, 'session')
  const sample = command === 'open' ? path.join(import.meta.dirname, 'sample.json') : undefined
  const result = await run(command, session, sample)
  console.log(command === 'close' ? 'Closed.' : result.url)
} catch (error) {
  console.error('Workshop: ' + error.message)
  process.exitCode = 1
}
