import fs from 'node:fs'
import children from 'node:child_process'
import { syncBuiltinESMExports } from 'node:module'

const execute = children.execFileSync
children.execFileSync = (file, args, options) => {
  if (options?.env?.LAVISH_AXI_STATE_DIR)
    options.env.NODE_OPTIONS = '--import=' + import.meta.url
  return execute(file, args, options)
}
const rename = fs.renameSync
fs.renameSync = (from, to) => {
  if (fs.existsSync(to + '.blocked')) throw Error('EACCES: cannot rename to ' + to)
  return rename(from, to)
}
syncBuiltinESMExports()
