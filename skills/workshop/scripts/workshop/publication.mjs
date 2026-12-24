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

export function switchPublication(staging) {
  const from = path.join(staging, 'publish')
  if (fs.lstatSync(from).isSymbolicLink()) return fs.renameSync(from, path.join(staging, 'current'))
  try {
    const previous = fs.lstatSync(path.join(staging, 'old', 'state.json'), { bigint: true })
    const saved = fs.lstatSync(savedState(staging), { bigint: true })
    if (previous.dev !== saved.dev || previous.ino !== saved.ino) throw Error('Review changed')
    fs.renameSync(from, savedState(staging))
  } catch (error) {
    if (publicationVersion(staging) !== 'new')
      throw Error('Could not publish the Workshop review. Retry this command.', { cause: error })
  }
}
