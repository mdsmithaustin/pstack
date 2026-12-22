import fs from 'node:fs'
import path from 'node:path'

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

export function checkOriginal(staging, name, dest, linked = false) {
  const stat = { bigint: true, throwIfNoEntry: false }
  const previous = fs.statSync(path.join(staging, 'old', name), stat)
  const entry = fs.lstatSync(dest, stat)
  if (linked && !entry?.isSymbolicLink()) throw new ReviewChanged(dest)
  const actual = linked ? fs.statSync(dest, stat) : entry
  if (actual?.dev !== previous?.dev || actual?.ino !== previous?.ino) throw new ReviewChanged(dest)
  if (!actual) return
  const original = path.join(staging, 'original', name)
  if (!actual.isFile() || !fs.readFileSync(dest).equals(fs.readFileSync(original))) throw new ReviewChanged(dest)
}

export function switchPublication(staging, from = path.join(staging, 'publish')) {
  const linked = fs.lstatSync(from).isSymbolicLink()
  for (const name of publicationFiles) {
    if (!fs.existsSync(path.join(staging, 'original', name)) && !fs.existsSync(path.join(staging, 'expected', name))) continue
    const dest = path.join(path.dirname(staging), name)
    checkOriginal(staging, name, dest, linked)
  }
  if (linked) return fs.renameSync(from, path.join(staging, 'current'))
  try {
    fs.renameSync(from, savedState(staging))
  } catch (error) {
    if (publicationVersion(staging) !== 'new')
      throw Error('Could not publish the Workshop review. Retry this command.', { cause: error })
  }
}
