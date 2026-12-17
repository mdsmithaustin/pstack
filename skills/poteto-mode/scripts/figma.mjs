#!/usr/bin/env node
import { readFileSync, realpathSync, statSync } from 'node:fs'
import { basename } from 'node:path'
import { pack, validate, compare, propose } from './figma/review.mjs'
import { transfer } from './figma/transfer.mjs'

function read(file) {
  if (statSync(file).size > 8000000) throw Error('Use a smaller review file')
  return JSON.parse(readFileSync(file, 'utf8'))
}
function design(path) {
  const input = read(path)
  return input.questions ? input : input.design
}
function run(cmd, ...args) {
  const [a, b, c, d, e] = args
  if (cmd === 'pack' && args.length === 2) return pack(design(a), read(b))
  if (cmd === 'serve' && args.length <= 1) {
    const server = transfer(a ? validate(read(a)) : undefined)
    server.listen(0, '127.0.0.1', () => console.log('http://127.0.0.1:' + server.address().port + '/'))
    return
  }
  if (cmd === 'diff' && args.length === 3) return compare(read(a), design(b), read(c))
  if (cmd === 'propose' && args.length === 5) {
    const status = read(d)
    if (basename(b) !== 'current.json' || realpathSync(status.design) !== realpathSync(b))
      throw Error('Use current.json from the matching workshop status')
    return propose(read(a), design(b), read(c), status, e)
  }
  throw Error(
    'Usage: node figma.mjs pack DESIGN BRIEF | serve [BASE] | diff BASE CURRENT SELECTION | propose BASE CURRENT SELECTION STATUS ID=INDEX',
  )
}
try {
  const result = run(...process.argv.slice(2))
  if (result) console.log(JSON.stringify(result, null, 2))
} catch (error) {
  console.error(error.message)
  process.exitCode = 1
}
