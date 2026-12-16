#!/usr/bin/env node
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import { createHash } from 'node:crypto'
import { execFileSync } from 'node:child_process'
import { pathToFileURL } from 'node:url'

process.umask(0o077)

function prepare() {
  const source = path.join(import.meta.dirname, 'workshop')
  const hash = createHash('sha256').update(process.platform + process.arch + process.versions.modules)
  const files = fs
    .readdirSync(source)
    .filter((f) => /\.(jsx|css|mjs|json|txt)$/.test(f))
    .sort()
  for (const file of files) hash.update(file).update(fs.readFileSync(path.join(source, file)))
  const root = path.resolve(
    process.env.XDG_CACHE_HOME || path.join(os.homedir(), '.cache'),
    'pstack',
    'workshop',
  )
  const target = path.join(root, hash.digest('hex').slice(0, 24))
  if (!fs.existsSync(target)) {
    fs.mkdirSync(root, { recursive: true })
    const tmp = fs.mkdtempSync(path.join(root, 'build-'))
    try {
      for (const file of files) fs.copyFileSync(path.join(source, file), path.join(tmp, file))
      const opts = { cwd: tmp, stdio: ['ignore', 2, 2] }
      execFileSync('npm', ['ci', '--ignore-scripts', '--prefer-offline', '--no-fund', '--no-audit'], opts)
      execFileSync(process.execPath, ['build.mjs'], opts)
      try {
        fs.renameSync(tmp, target)
      } catch (err) {
        if (!fs.existsSync(target)) throw err
      }
    } finally {
      fs.rmSync(tmp, { recursive: true, force: true })
    }
  }
  return target
}
const [cmd, folder, arg] = process.argv.slice(2)
try {
  if (+process.versions.node.split('.')[0] < 22) throw Error('Workshop needs Node 22 or later')
  if (cmd === 'prepare') console.log(prepare())
  else if (
    folder &&
    ['open', 'reopen', 'next', 'reply', 'preview', 'revise', 'close', 'status', 'exchange'].includes(cmd)
  ) {
    const { run } = await import(pathToFileURL(path.join(prepare(), 'session.mjs')))
    console.log(JSON.stringify(await run(cmd, path.resolve(folder), arg)))
  } else
    throw Error(
      'Usage: node workshop.mjs prepare | open DIR [design.json] | next DIR [seconds] | preview|reply|revise DIR response.json | exchange DIR [seconds] | status|reopen|close DIR',
    )
} catch (error) {
  console.error('Workshop: ' + error.message)
  process.exitCode = 1
}
