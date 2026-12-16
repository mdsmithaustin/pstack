import fs from 'node:fs'
import { createHash } from 'node:crypto'
import { json } from './model.mjs'

export function moduleStore(dir) {
  const root = dir + '/modules'
  fs.mkdirSync(root, { recursive: true })
  function pack(_, v) {
    if (!Array.isArray(v) || _ !== 'experiments') return v
    return v.map((exp) => {
      const body = json(exp)
      const key = createHash('sha256').update(body).digest('hex')
      const name = root + '/' + key + '.json'
      if (!fs.existsSync(name)) fs.writeFileSync(name, body, { flag: 'wx' })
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
