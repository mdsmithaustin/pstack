import { createHash } from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { editorRequest } from '../../skills/workshop/scripts/workshop/editor-request.mjs'

export async function withReview(root, dir, url, close, test) {
  const runtime = path.join(fs.realpathSync(dir), 'runtime', 'state.json')
  const id = createHash('sha256').update(runtime).digest('hex').slice(0, 16)
  const origin = 'http://127.0.0.1:' + new URL(url).port
  let failure
  try {
    await test()
  } catch (error) {
    failure = error
  }
  try {
    close()
  } catch (error) {
    failure ??= error
    await editorRequest(origin, id, origin + '/shutdown', { method: 'POST' }, 3000).catch(() => {})
  }
  try {
    fs.rmSync(root, { recursive: true, force: true })
  } catch (error) {
    failure ??= error
  }
  if (failure) throw failure
}
