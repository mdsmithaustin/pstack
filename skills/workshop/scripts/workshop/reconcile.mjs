import { locate, spliceSection } from './sections.mjs'

// Combine only separate whole-line edits. Leave overlapping edits to the reviewer.
function span(base, changed) {
  let start = 0,
    tail = 0
  const limit = Math.min(base.length, changed.length)
  while (start < limit && base[start] === changed[start]) start++
  while (start + tail < limit && base.at(-tail - 1) === changed.at(-tail - 1)) tail++
  return { start, end: base.length - tail, lines: changed.slice(start, changed.length - tail) }
}

export function compareDraft(draft, latest) {
  const id = draft.section
  const base = locate(draft.baseBrief, id),
    mine = locate(draft.brief, id),
    theirs = locate(latest, id)
  if (!base || !mine || !theirs || (id && spliceSection(draft.baseBrief, base, mine.text) !== draft.brief))
    return { missing: true }
  const apply = (text) => spliceSection(latest, theirs, text)
  const separate = (merged) => ({ base: base.text, mine: mine.text, theirs: theirs.text, merged, apply })
  if (base.text === mine.text || mine.text === theirs.text) return separate(theirs.text)
  if (base.text === theirs.text) return separate(mine.text)
  const lines = base.text.split('\n')
  const own = span(lines, mine.text.split('\n'))
  const saved = span(lines, theirs.text.split('\n'))
  const [first, last] = own.start < saved.start ? [own, saved] : [saved, own]
  if (first.end <= last.start && first.start !== last.start) {
    for (const edit of [last, first]) lines.splice(edit.start, edit.end - edit.start, ...edit.lines)
    return separate(lines.join('\n'))
  }
  const start = first.start
  const end = Math.max(own.end, saved.end)
  const part = (edit) => {
    const partLines = [...lines.slice(start, edit.start), ...edit.lines, ...lines.slice(edit.end, end)]
    return partLines.length ? partLines.join('\n') : null
  }
  return {
    base: lines.slice(start, end).join('\n'),
    mine: part(own),
    theirs: part(saved),
    merged: null,
    apply: (text) =>
      apply([...lines.slice(0, start), ...(text == null ? [] : [text]), ...lines.slice(end)].join('\n')),
  }
}

export function reconcileNotes(draft, latest) {
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b)
  const index = (notes) => new Map(notes.map((n) => [n.id, n]))
  const original = index(draft.baseNotes),
    mine = index(draft.notes),
    result = index(latest)
  let disputed = 0
  for (const id of new Set([...original.keys(), ...mine.keys()])) {
    const before = original.get(id),
      local = mine.get(id),
      current = result.get(id)
    if (same(local, before) || same(local, current)) continue
    if (same(before, current)) {
      if (local) result.set(id, local)
      else result.delete(id)
    } else {
      disputed++
      if (local) {
        const key = current ? crypto.randomUUID() : id
        result.set(key, { ...local, id: key })
      }
    }
  }
  return { notes: [...result.values()], disputed }
}
