const z = require('node:zlib'),
  { types, version } = require('./schema.json')
function encode(data) {
  let ar = []
  function uint(v) {
    v >>>= 0
    while (v > 127) {
      ar.push(128 | (v & 127))
      v >>>= 7
    }
    ar.push(v)
  }
  function int(v) {
    uint((v << 1) ^ (v >> 31))
  }
  function str(v) {
    ar.push(...Buffer.from(v), 0)
  }
  function float(v) {
    let b = Buffer.alloc(4)
    b.writeFloatLE(v)
    let n = b.readUInt32LE()
    if (!v) ar.push(0)
    else {
      b.writeUInt32LE(((n << 9) | (n >>> 23)) >>> 0)
      ar.push(...b)
    }
  }
  function val(i, v) {
    if (v == null) throw Error('missing ' + i)
    if (i < 0) return [null, (x) => ar.push(+x), (x) => ar.push(x), int, uint, float, str][-i](v)
    let t = types[i]
    if (!t.kind) {
      let k = Object.keys(t.fields).find((k) => t.fields[k].name === v)
      if (!k) throw Error(t.name + ' ' + v)
      return uint(k)
    }
    for (let [k, f] of Object.entries(t.fields)) {
      let w = Object.hasOwn(v, f.name) ? v[f.name] : undefined
      if (t.kind == 2) {
        if (w == null) continue
        uint(k)
      }
      if (f.array) {
        uint(w.length)
        for (let a of w) val(f.datatype, a)
      } else val(f.datatype, w)
    }
    if (t.kind == 2) uint(0)
  }
  const u = (n) => {
    let b = Buffer.alloc(4)
    b.writeUInt32LE(n)
    return b
  }
  let list = [Buffer.from('fig-kiwi'), u(version)]
  function flush() {
    let b = z.deflateRawSync(Buffer.from(ar))
    list.push(u(b.length), b)
    ar = []
  }
  uint(types.length)
  for (let t of types) {
    str(t.name)
    ar.push(t.kind)
    uint(Object.keys(t.fields).length)
    for (let [k, f] of Object.entries(t.fields)) {
      str(f.name)
      int(f.datatype)
      ar.push(+f.array)
      uint(k)
    }
  }
  flush()
  val(
    types.findIndex((t) => t.name === 'Message'),
    data,
  )
  flush()
  let meta = Buffer.from(
    JSON.stringify({ fileKey: data.pasteFileKey, pasteID: data.pasteID, dataType: 'scene' }),
  ).toString('base64')
  return (
    '<meta charset="utf-8"><div><span data-metadata="<!--(figmeta)' +
    meta +
    '(/figmeta)-->"></span><span data-buffer="<!--(figma)' +
    Buffer.concat(list).toString('base64') +
    '(/figma)-->"></span></div>'
  )
}
module.exports = encode
