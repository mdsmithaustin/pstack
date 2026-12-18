const z = require('zlib')
module.exports = (buf) => {
  if (buf.length > 8000000 || buf.toString('ascii', 0, 8) !== 'fig-kiwi')
    throw Error('Expected a Figma Design selection')
  let budget = 300000,
    p = 12,
    a,
    i
  function next() {
    let size = buf.readUInt32LE(p)
    p += 4
    if (p + size > buf.length) throw Error('Truncated block')
    let b = buf.subarray(p, p + size)
    p += size
    i = 0
    a =
      b.readUInt32LE() === 0xfd2fb528
        ? z.zstdDecompressSync(b, { maxOutputLength: 16000000 })
        : z.inflateRawSync(b, { maxOutputLength: 16000000 })
  }
  function byte() {
    if (i >= a.length) throw Error('EOF')
    return a[i++]
  }
  function uint() {
    let n = 0,
      j = 0,
      b
    do {
      b = byte()
      n += (b & 127) * 2 ** j
      j += 7
    } while (b > 127 && j < 70)
    return n
  }
  function int() {
    let v = uint()
    return v % 2 ? -(v + 1) / 2 : v / 2
  }
  function str() {
    let j = a.indexOf(0, i)
    if (j < 0) throw Error('text')
    let s = a.toString('utf8', i, j)
    i = j + 1
    return s
  }
  function float() {
    if (i >= a.length) throw Error('Missing float')
    if (!a[i]) return ++i && 0
    let n = a.readUInt32LE(i)
    i += 4
    let b = Buffer.alloc(4)
    b.writeUInt32LE(((n >>> 9) | (n << 23)) >>> 0)
    return b.readFloatLE()
  }
  function arr(f) {
    let count = uint()
    if ((budget -= count) < 0) throw Error('array')
    return Array.from({ length: count }, () => f())
  }
  next()
  const types = arr(() => {
    let name = str(),
      kind = byte(),
      fields = Object.create(null)
    arr(() => {
      let key = str(),
        dt = int(),
        array = byte()
      fields[uint()] = { key, dt, array }
    })
    return { name, kind, fields }
  })
  function value(dt, depth = 0) {
    if (depth > 64 || --budget < 0) throw Error('Selection too complex')
    if (dt < 0) return [null, byte, byte, int, uint, float, str, int, uint][-dt]()
    const t = types[dt]
    if (!t.kind) return t.fields[uint()]?.key
    let o = Object.create(null)
    for (let j = 1; ; j++) {
      let k = t.kind == 2 ? uint() : j
      if (!k) break
      let f = t.fields[k]
      if (!f) {
        if (t.kind === 2) throw Error('Unknown field')
        break
      }
      if (f.array && f.dt === -2) {
        let n = uint()
        if (n > a.length - i) throw Error('Truncated bytes')
        i += n
        continue
      }
      o[f.key] = f.array ? arr(() => value(f.dt, depth + 1)) : value(f.dt, depth + 1)
    }
    return o
  }
  next()
  const msg = value(types.findIndex((t) => t.name === 'Message'))
  if (!Array.isArray(msg.nodeChanges) || msg.nodeChanges.length > 2000) throw Error('Select fewer layers')
  return msg.nodeChanges
}
