import scene from './scene.cjs'
import decode from './decode.cjs'
import { validate } from './review.mjs'

export function render(base) {
  const { stamp, question: q, revision, owner, reviewers, example, paths } = validate(base)
  const { page, frame, rect, txt, link, render } = scene()
  const ink = '102F30',
    muted = '486663',
    lime = 'D5F38A',
    paper = 'F6F6ED',
    white = 'FFFFFF'
  const pages = ['Review', ...paths.map((_, i) => 'Option ' + i)].map((name, i) =>
    frame(page, 'Alignment / ' + q.id + ' / ' + name, 1160 * i, 0, 1120, 760, paper),
  )
  const text = (p, x, y, t, size = 16, color = ink, name) => txt(p, x, y, t, size, color, 'Medium', name)
  const bold = (p, x, y, t, size = 18, color = ink) => txt(p, x, y, t, size, color, 'Bold')
  function lines(p, x, y, value, width, maxSize = 22, color = ink) {
    const rows = []
    let row = ''
    for (let word of value.split(/ +/)) {
      if (row && (row + ' ' + word).length > width) {
        rows.push(row)
        row = ''
      }
      row += (row ? ' ' : '') + word
    }
    rows.push(row)
    const size = Math.min(maxSize, Math.floor((maxSize * width) / Math.max(...rows.map((s) => s.length))))
    if (size < 12 || rows.length > 4) throw Error('Shorten the text or split the review into smaller examples')
    rows.forEach((line, i) => text(p, x, y + i * size * 1.33, line, size, color))
  }
  function button(p, x, y, w, label, dest, color = ink) {
    const btn = frame(p, 'Open ' + dest.name, x, y, w, 52, color, 16)
    bold(btn, 18, 14, label, 17, color === ink ? white : ink)
    bold(btn, w - 42, 12, '→', 20, color === ink ? lime : ink)
    link(btn, dest)
  }
  const [home, ...branches] = pages
  for (const [i, p] of pages.entries()) {
    bold(p, 44, 32, 'ALIGNMENT     /     ' + q.id + '     /     ' + revision, 16)
    text(p, 724, 32, 'Decision owner    /    ' + owner, 16, muted)
    rect(p, 'Divider', 44, 81, 1032, 1, 'CBD7CA')
    if (i) button(p, 44, 665, 275, 'Return to review', home)
  }
  const prefix = 'Alignment.'
  text(home, 0, 0, stamp, 4, ink, prefix + 'base').visible = false
  lines(home, 44, 102, q.prompt, 70, 22)
  rect(home, 'Alternatives', 44, 240, 493, 480, ink, 25)
  bold(home, 69, 266, 'TRY EACH OUTCOME', 16, lime)
  q.options.forEach((option, i) => {
    const btn = frame(home, 'Try ' + i, 67, 310 + i * 78, 445, 71, i === q.answer ? lime : white, 13)
    bold(btn, 16, 21, String(i), 20)
    lines(btn, 52, 9, option, 36, 13)
    link(btn, branches[i])
  })
  bold(home, 570, 243, 'Proposed option', 20)
  rect(home, 'Choice', 930, 226, 128, 55, lime, 15)
  text(home, 984, 236, String(q.answer), 26, ink, prefix + 'choice')
  text(home, 570, 294, 'Edit the number in Design. Add one note per role.', 17, muted)
  text(home, 570, 323, 'Ask a question, support, challenge or request a check.', 16, muted)
  reviewers.forEach((seat, i) => {
    let y = 370 + 78 * i
    rect(home, 'Review slot', 568, y, 501, 72, white, 13)
    bold(home, 585, y + 10, seat, 14, muted)
    text(home, 585, y + 33, 'Awaiting response', 16, ink, prefix + 'note.' + i)
  })
  text(home, 571, 698, 'An opinion here cannot authorize work.', 15, muted)
  paths.forEach(({ result, action, steps }, i) => {
    const p = branches[i]
    bold(p, 44, 113, 'OPTION  ' + i, 16, muted)
    lines(p, 179, 102, q.options[i], 57, 24)
    rect(p, 'Buyer screen', 44, 222, 408, 408, white, 25)
    bold(p, 72, 251, 'EXAMPLE', 14, muted)
    lines(p, 72, 283, example, 40, 14, muted)
    lines(p, 72, 400, result, 28, 19)
    button(p, 68, 550, 360, action, home, lime)
    bold(p, 490, 236, 'TRACE    /    EXPECTED BEHAVIOR', 15, muted)
    rect(p, 'Timeline', 504, 288, 2, Math.max(1, (steps.length - 1) * 57), 'B4C9B8')
    steps.forEach((step, j) => {
      let y = 277 + j * 57
      rect(p, 'Step', 489, y, 32, 32, ink, 16)
      bold(p, 500, y + 6, String(j + 1), 14, lime)
      lines(p, 541, y + 3, step, 57, 15)
    })
    button(p, 794, 665, 274, 'Next alternative', branches[(i + 1) % branches.length])
  })
  return render()
}
function guid(g) {
  if (!Number.isSafeInteger(g?.sessionID) || !Number.isSafeInteger(g.localID)) throw Error('Missing layer ID')
  return g.sessionID + ':' + g.localID
}
function label(s) {
  if (typeof s !== 'string' || s.length > 4096) throw Error('Shorten or narrow the selection')
  return s
}
export function inspect(payload, base) {
  if (typeof payload !== 'string' || payload.length > 8000000 || !/^[A-Za-z0-9+/]+=*$/.test(payload))
    throw Error('Paste a small Design selection')
  const all = decode(Buffer.from(payload, 'base64'))
  if (new Set(all.map((n) => guid(n.guid))).size !== all.length) throw Error('Duplicate layer identities')
  if (!base) {
    const layers = all
      .filter((n) => !['DOCUMENT', 'CANVAS'].includes(n.type))
      .map((n) => {
        const actions = (n.prototypeInteractions || [])
          .filter((a) => !a.isDeleted)
          .flatMap((a) => a.actions || [])
        return {
          id: guid(n.guid),
          parent: n.parentIndex ? guid(n.parentIndex.guid) : null,
          type: label(n.type),
          name: label(n.name || ''),
          visible: n.visible !== false,
          text: n.type === 'TEXT' ? label(n.textData?.characters || '') : undefined,
          box: [n.transform?.m02, n.transform?.m12, n.size?.x, n.size?.y].map((v) =>
            Number.isFinite(v) ? v : null,
          ),
          targets: actions.filter((a) => a.transitionNodeID).map((a) => guid(a.transitionNodeID)),
        }
      })
    return { format: 'alignment.inventory/1', layers }
  }
  const { stamp, question: q, reviewers } = validate(base)
  const frames = all.filter((n) => n.type === 'FRAME' && n.name === 'Alignment / ' + q.id + ' / Review')
  if (frames.length !== 1) throw Error('Copy one review frame')
  const node = guid(frames[0].guid)
  const fixed = (nodes, root) => {
    const members = new Set([root])
    for (let depth = 0; depth < 3; depth++)
      for (const n of nodes)
        if (n.parentIndex && members.has(guid(n.parentIndex.guid))) members.add(guid(n.guid))
    return nodes
      .filter(
        (n) =>
          members.has(guid(n.guid)) &&
          n.type === 'TEXT' &&
          !/^Alignment\.(base|choice|note\.\d+)$/.test(n.name),
      )
      .map((n) => label(n.textData?.characters))
      .sort()
  }
  const expected = decode(Buffer.from(render(base).split('(figma)')[1].split('(')[0], 'base64'))
  const root = expected.find((n) => n.name === frames[0].name)
  if (JSON.stringify(fixed(expected, guid(root.guid))) !== JSON.stringify(fixed(all, node)))
    throw Error('Review text changed. Remap the selection first.')
  const read = (field) => {
    const matches = all.filter((n) => n.name === 'Alignment.' + field)
    if (matches.length !== 1 || matches[0].type !== 'TEXT' || guid(matches[0].parentIndex.guid) !== node)
      throw Error('Missing, moved or repeated field')
    return label(matches[0].textData?.characters).trim()
  }
  if (read('base') !== stamp) throw Error('Different base revision')
  const choice = read('choice')
  if (!/^[0-3]$/.test(choice) || !q.options[+choice]) throw Error('Use an option number on the card')
  return {
    format: 'alignment.selection/1',
    node,
    stamp,
    choice: +choice,
    notes: reviewers.map((_, i) => read('note.' + i)),
  }
}
