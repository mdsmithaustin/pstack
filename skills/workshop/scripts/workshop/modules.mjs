import fs from 'node:fs'
import { createHash, randomUUID } from 'node:crypto'
import { json } from './model.mjs'

export function moduleStore(dir) {
  const root = dir + '/modules'
  function pack(_, v) {
    if (!Array.isArray(v) || _ !== 'experiments') return v
    return v.map((exp) => {
      const body = json(exp)
      const key = createHash('sha256').update(body).digest('hex')
      const name = root + '/' + key + '.json'
      if (!fs.existsSync(name)) {
        fs.mkdirSync(root, { recursive: true })
        const temp = name + '.new-' + randomUUID()
        const fd = fs.openSync(temp, 'wx')
        const { ino } = fs.fstatSync(fd)
        try {
          fs.writeFileSync(fd, body)
          try {
            fs.linkSync(temp, name)
          } catch (error) {
            if (error.code !== 'EEXIST') throw error
          }
        } finally {
          fs.closeSync(fd)
          if (fs.lstatSync(temp, { throwIfNoEntry: false })?.ino === ino) fs.unlinkSync(temp)
        }
      }
      if (!fs.lstatSync(name).isFile() || !fs.readFileSync(name).equals(Buffer.from(body)))
        throw Error('Experiment changed')
      return { id: exp.id, key }
    })
  }
  function unpack(k, v) {
    if (k !== 'experiments' || !Array.isArray(v)) return v
    return v.map((ref) => {
      if (!/^[a-f0-9]{64}$/.test(ref.key)) return ref
      const body = fs.readFileSync(root + '/' + ref.key + '.json', 'utf8')
      if (createHash('sha256').update(body).digest('hex') !== ref.key) throw Error('Experiment changed')
      return JSON.parse(body)
    })
  }
  return { pack, unpack }
}
