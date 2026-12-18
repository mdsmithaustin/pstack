module.exports = function scene() {
  let nodes = [],
    pos = new Map(),
    id = 0
  const guid = () => ({ sessionID: 0, localID: id++ })
  const paint = (s) => ({
    type: 'SOLID',
    color: {
      r: parseInt(s.slice(0, 2), 16) / 255,
      g: parseInt(s.slice(2, 4), 16) / 255,
      b: parseInt(s.slice(4, 6), 16) / 255,
      a: 1,
    },
    opacity: 1,
    visible: true,
    blendMode: 'NORMAL',
  })
  function shape(p, type, name, x = 0, y = 0, w = 0, h = 0, c, r = 0, a = 0) {
    let k = pos.get(p) || 0
    pos.set(p, k + 1)
    let n = {
      guid: guid(),
      type,
      name,
      phase: 'CREATED',
      opacity: 1,
      visible: true,
      blendMode: 'PASS_THROUGH',
      mask: false,
    }
    if (p) n.parentIndex = { guid: p.guid, position: '!' + String(k + 1000) }
    if (w)
      Object.assign(n, {
        size: { x: w, y: h },
        transform: { m00: Math.cos(a), m10: Math.sin(a), m01: -Math.sin(a), m11: Math.cos(a), m02: x, m12: y },
        fillPaints: c ? [paint(c)] : [],
        strokePaints: [],
        strokeWeight: 1,
        strokeAlign: 'INSIDE',
        cornerRadius: r,
      })
    nodes.push(n)
    return n
  }
  let page = shape(shape(null, 'DOCUMENT', 'Review'), 'CANVAS', 'Review')
  const frame = (p, ...args) => shape(p, 'FRAME', ...args),
    rect = (p, ...args) => shape(p, 'RECTANGLE', ...args)
  function txt(p, x, y, text, sz, c, b = 'Regular', name = text) {
    let n = shape(p, 'TEXT', name, x, y, Math.ceil(text.length * sz * 0.59), Math.ceil(sz * 1.25), c)
    Object.assign(n, {
      fontSize: sz,
      fontName: { family: 'Inter', style: b, postscript: 'Inter-' + b.replaceAll(' ', '') },
      textData: { characters: text },
      textAutoResize: 'WIDTH_AND_HEIGHT',
      autoRename: false,
      textAlignHorizontal: 'LEFT',
      textAlignVertical: 'TOP',
      lineHeight: { value: sz * 1.25, units: 'PIXELS' },
    })
    return n
  }
  function link(n, t) {
    n.prototypeInteractions = [
      {
        id: guid(),
        event: { interactionType: 'ON_CLICK' },
        actions: [
          {
            connectionType: 'INTERNAL_NODE',
            navigationType: 'NAVIGATE',
            transitionNodeID: t.guid,
            transitionType: 'DISSOLVE',
            transitionDuration: 0.18,
            easingType: 'OUT_CUBIC',
          },
        ],
        isDeleted: false,
      },
    ]
  }
  function render() {
    let data = {
      type: 'NODE_CHANGES',
      sessionID: 0,
      ackID: 0,
      nodeChanges: nodes,
      blobs: [],
      pasteID: Math.floor(Math.random() * 100000),
      pasteFileKey: 'LocalAlignmentReview',
      pasteIsPartiallyOutsideEnclosingFrame: false,
      isCut: false,
      pasteEditorType: 'DESIGN',
    }
    const encoded = require('./encode.cjs')(data)
    return encoded
  }
  return { page, frame, rect, txt, link, render }
}
