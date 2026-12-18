// These functions run inside Figma's Plugin API. Only serialized data crosses the boundary.
async function specProgram() {
  if (!figma.spec) return { problem: 'disabled' }
  const { node, title, content, before, standalone } = input
  let id = node
  const createdNodeIds = []
  const read = async (specNodeId) => {
    const root = await figma.getNodeByIdAsync(specNodeId)
    if (!root || root.type !== 'SPEC_BLOCK' || root.specBlockType !== 'DOCUMENT') return null
    const doc = await figma.spec.getContent({ specNodeId })
    return { id: specNodeId, markdown: doc.markdown, more: !!doc.hasMore }
  }
  if (!id && standalone) {
    const roots = figma.currentPage
      .findAllWithCriteria({ types: ['SPEC_BLOCK'] })
      .filter((n) => n.specBlockType === 'DOCUMENT')
    if (roots.length !== 1) return { problem: 'target' }
    id = roots[0].id
  }
  if (input.action === 'read') {
    const original = id && (await read(id))
    if (!original) return { problem: 'target' }
    if (input.proposal) original.proposal = await read(input.proposal)
    return { workshop: original }
  }
  if (standalone && id && input.action === 'update') {
    const original = await read(id)
    if (!original || original.more || original.markdown !== before) return { problem: 'changed' }
    const { pattern, newText } = input.change
    try {
      await figma.spec.editContent({ specNodeId: id, edits: [{ pattern, newText }] })
    } catch {
      return { problem: 'mismatch' }
    }
    return { mutatedNodeIds: [id], workshop: await read(id) }
  }
  const propose = input.action === 'propose'
  if (standalone || (propose ? !id : input.action !== 'create' || id)) return { problem: 'target' }
  if (propose) {
    const original = await read(id)
    if (!original || original.more || original.markdown !== before) return { problem: 'changed' }
    let page = await figma.getNodeByIdAsync(id)
    while (page && page.type !== 'PAGE') page = page.parent
    if (!page) return { problem: 'target' }
    if (page.id !== figma.currentPage.id) await figma.setCurrentPageAsync(page)
  }
  // The original stays read-only even if a teammate edits it during creation.
  const x = figma.currentPage.children.reduce((a, n) => Math.max(a, n.x + n.width + 160), 120)
  const created = await figma.spec.createOnCanvasAsync({ title, content })
  if (!created.specNodeId || created.specNodeId === id) return { problem: 'target' }
  createdNodeIds.push(created.specNodeId)
  const root = await figma.getNodeByIdAsync(created.specNodeId)
  if (root && 'x' in root) {
    root.x = x
    root.y = 120
  }
  const workshop = await read(created.specNodeId)
  if (propose) workshop.source = await read(id)
  return { createdNodeIds, mutatedNodeIds: [], workshop }
}

async function jamProgram() {
  if (figma.editorType !== 'figjam') return { problem: 'target' }
  let section
  const createdNodeIds = [],
    mutatedNodeIds = [],
    pairs = []
  if (input.action === 'create') {
    const x = figma.currentPage.children.reduce((a, n) => Math.max(a, n.x + n.width + 160), 120)
    section = figma.createSection()
    section.name = input.title
    section.x = x
    section.y = 120
    section.fills = [{ type: 'SOLID', color: { r: 0xf5 / 255, g: 0xfb / 255, b: 1 } }]
    section.resize(928, 400)
    createdNodeIds.push(section.id)
    let y = 44
    for (const [content, size, style, blue] of [
      [input.title, 30, 'Bold', false],
      [input.intro, 19, 'Regular', false],
      [input.invitation, 17, 'Medium', true],
    ]) {
      if (!content) continue
      const label = figma.createText()
      section.appendChild(label)
      await figma.loadFontAsync(label.fontName)
      const font = { family: 'Inter', style }
      await figma.loadFontAsync(font)
      label.fontName = font
      label.fontSize = size
      label.characters = content
      label.textAutoResize = 'HEIGHT'
      label.resize(section.width - 96, label.height)
      label.x = 48
      label.y = y
      y += label.height + 16
      label.fills = [
        {
          type: 'SOLID',
          color: blue
            ? { r: 33 / 255, g: 78 / 255, b: 224 / 255 }
            : { r: 22 / 255, g: 34 / 255, b: 56 / 255 },
        },
      ]
      createdNodeIds.push(label.id)
    }
  } else {
    section = await figma.getNodeByIdAsync(input.node)
    if (!section || section.type !== 'SECTION') return { problem: 'target' }
    let page = section.parent
    while (page && page.type !== 'PAGE') page = page.parent
    if (!page) return { problem: 'target' }
    if (page.id !== figma.currentPage.id) await figma.setCurrentPageAsync(page)
  }
  const cards = () =>
    section
      .findAllWithCriteria({ types: ['STICKY'] })
      .map((n) => ({ id: n.id, text: n.text.characters }))
      .sort((a, b) => (a.id < b.id ? -1 : 1))
  if (input.action === 'update' && JSON.stringify(cards()) !== JSON.stringify(input.before))
    return { problem: 'changed' }
  if (input.action !== 'read') {
    const colors = {
      Idea: [255, 226, 153],
      Question: [168, 218, 255],
      Objection: [255, 184, 168],
      Addressed: [230, 230, 230],
    }
    const bottom = section.children.reduce((y, n) => Math.max(y, n.y + n.height + 36), 64)
    let x = 48,
      y = bottom,
      height = 0
    for (const item of input.items) {
      const card = figma.createSticky()
      createdNodeIds.push(card.id)
      section.appendChild(card)
      await figma.loadFontAsync(card.text.fontName)
      card.text.characters = item.text
      const [r, g, b] = colors[item.disposition]
      card.fills = [{ type: 'SOLID', color: { r: r / 255, g: g / 255, b: b / 255 } }]
      if (x > 48 && x + card.width + 48 > section.width) {
        y += height + 36
        x = 48
        height = 0
      }
      card.x = x
      card.y = y
      x += card.width + 32
      height = Math.max(height, card.height)
      pairs.push({ id: card.id, local: item.id })
    }
    section.resize(Math.max(section.width, 336), Math.max(section.height, y + height + 72))
    if (input.action === 'update') mutatedNodeIds.push(section.id)
  }
  return {
    createdNodeIds,
    mutatedNodeIds,
    workshop: { id: section.id, title: section.name, cards: cards(), pairs },
  }
}

export function canvasCode(input) {
  const fn = input.kind === 'spec' ? specProgram : jamProgram
  const source = fn.toString()
  const code =
    'const input = ' +
    JSON.stringify(input) +
    ';\n' +
    source.slice(source.indexOf('{') + 1, source.lastIndexOf('}'))
  if (Buffer.byteLength(JSON.stringify(code)) > 94000)
    throw Error('Selection too large for Figma. Narrow this exchange.')
  return code
}
