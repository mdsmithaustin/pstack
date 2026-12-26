import fs from 'node:fs'
import children from 'node:child_process'
import { syncBuiltinESMExports } from 'node:module'

const execute = children.execFileSync
children.execFileSync = (file, args, options) => {
  if (options?.env?.LAVISH_AXI_STATE_DIR)
    options.env.NODE_OPTIONS = '--import=' + import.meta.url
  return execute(file, args, options)
}
for (const method of ['renameSync', 'linkSync']) {
  const install = fs[method]
  fs[method] = (from, to) => {
    if (fs.existsSync(to + '.rollback-blocked')) {
      fs.appendFileSync(to + '.attempts', from.includes('.displaced-') ? 'restore ' : 'install ')
      throw Error('Cannot install ' + to)
    }
    if (!from.includes('.displaced-') && fs.existsSync(to + '.blocked')) throw Error('EACCES: cannot rename to ' + to)
    return install(from, to)
  }
}
syncBuiltinESMExports()
