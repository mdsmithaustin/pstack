import fs from 'node:fs'
import path from 'node:path'
import { randomUUID } from 'node:crypto'

const savedState = staging => path.join(path.dirname(staging), 'state.json')

export function publicationVersion(staging) {
  const current = path.join(staging, 'current')
  try {
    const marker = fs.lstatSync(current, { bigint: true })
    if (marker.isSymbolicLink()) return fs.readlinkSync(current)
    const saved = fs.lstatSync(savedState(staging), { bigint: true })
    return marker.dev === saved.dev && marker.ino === saved.ino ? 'new' : 'old'
  } catch (error) {
    if (error.code !== 'ENOENT') throw error
  }
}

export const runtimeFiles = ['app.js', 'mermaid.min.js', 'NOTICE.txt']
export const publicationFiles = ['state.json', 'brief.md', 'poteto.md', 'current.json', 'handoff.md',
  'proposal.md', 'site/walkthrough.html', 'site/snapshot.json', 'site/index.html', ...runtimeFiles.map(name => path.join('site', name))]

export class ReviewChanged extends Error {
  constructor(file) {
    super('Review changed at ' + file + '. Retry this command.')
  }
}

const stat = { bigint: true, throwIfNoEntry: false }

export function verifyEntry(file, original) {
  const entry = fs.lstatSync(file, stat)
  if (!entry || entry.dev !== original.identity.dev || entry.ino !== original.identity.ino ||
      (original.bytes && !fs.readFileSync(file).equals(original.bytes))) throw new ReviewChanged(file)
}

function linkEntry(from, dest) {
  if (fs.lstatSync(from).isSymbolicLink()) fs.symlinkSync(fs.readlinkSync(from), dest)
  else fs.linkSync(from, dest)
}

export function installOutput(from, dest, original) {
  const claimed = original && dest + '.displaced-' + randomUUID()
  if (claimed) {
    try {
      fs.renameSync(dest, claimed)
    } catch (error) {
      if (error.code === 'ENOENT') throw new ReviewChanged(dest)
      throw error
    }
  }
  try {
    if (claimed) verifyEntry(claimed, original)
    if (from) linkEntry(from, dest)
  } catch (error) {
    if (claimed) {
      try {
        linkEntry(claimed, dest)
      } catch {
        throw new ReviewChanged(dest + ' (preserved ' + claimed + ')')
      }
      fs.unlinkSync(claimed)
    }
    if (error instanceof ReviewChanged || error.code === 'EEXIST') throw new ReviewChanged(dest)
    throw error
  }
  if (claimed) fs.unlinkSync(claimed)
}

export function checkOriginal(staging, name, dest, linked = false) {
  const previous = fs.statSync(path.join(staging, 'old', name), stat)
  const entry = fs.lstatSync(dest, stat)
  if (linked && !entry?.isSymbolicLink()) throw new ReviewChanged(dest)
  const actual = linked ? fs.statSync(dest, stat) : entry
  if (actual?.dev !== previous?.dev || actual?.ino !== previous?.ino) throw new ReviewChanged(dest)
  if (!actual) return
  const original = path.join(staging, 'original', name)
  const bytes = fs.readFileSync(original)
  if (!actual.isFile() || !fs.readFileSync(dest).equals(bytes)) throw new ReviewChanged(dest)
  return { identity: actual, bytes }
}

export function switchPublication(staging, from = path.join(staging, 'publish')) {
  const linked = fs.lstatSync(from).isSymbolicLink()
  let state
  for (const name of publicationFiles) {
    if (!fs.existsSync(path.join(staging, 'original', name)) && !fs.existsSync(path.join(staging, 'expected', name))) continue
    const dest = path.join(path.dirname(staging), name)
    const original = checkOriginal(staging, name, dest, linked)
    if (name === 'state.json') state = original
  }
  if (linked) return fs.renameSync(from, path.join(staging, 'current'))
  try {
    installOutput(from, savedState(staging), state)
  } catch (error) {
    if (error instanceof ReviewChanged) throw error
    if (publicationVersion(staging) !== 'new')
      throw Error('Could not publish the Workshop review. Retry this command.', { cause: error })
  }
}
