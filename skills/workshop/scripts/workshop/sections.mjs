import { defaultMarkdownParser } from 'prosemirror-markdown'

// The parser supplies line numbers. Never serialize adjacent Markdown through the editor.
export function sections(markdown) {
  const starts = [0]
  for (const line of markdown.matchAll(/\r\n?|\n/g)) starts.push(line.index + line[0].length)
  const tokens = defaultMarkdownParser.tokenizer.parse(markdown, {})
  const headings = []
  const parents = []
  for (const [i, token] of tokens.entries()) {
    if (token.type !== 'heading_open' || token.level !== 0) continue
    const depth = Number(token.tag.slice(1))
    while (parents.length && parents.at(-1).depth >= depth) parents.pop()
    const title = tokens[i + 1].content.trim()
    parents.push({ depth, title })
    const path = parents.map((h) => h.title)
    headings.push({
      id: JSON.stringify(parents),
      label: path.join(' / '),
      depth,
      from: starts[token.map[0]],
      start: starts[token.map[1]] ?? markdown.length,
    })
  }
  return headings.map((heading, index) => {
    const end = headings.slice(index + 1).find((h) => h.depth <= heading.depth)?.from ?? markdown.length
    const raw = markdown.slice(heading.start, end)
    const start = heading.start + (raw.match(/^(?:[ \t]*(?:\r\n?|\n))*/)?.[0].length || 0)
    const text = markdown.slice(start, end).trimEnd()
    return {
      ...heading,
      start,
      end: start + text.length,
      text,
      disabled: !text || !heading.label || headings.filter((h) => h.id === heading.id).length !== 1,
    }
  })
}

export function locate(markdown, id) {
  if (!id) return { id: '', label: 'Whole brief', start: 0, end: markdown.length, text: markdown }
  return sections(markdown).find((part) => !part.disabled && part.id === id)
}

export function spliceSection(markdown, part, text) {
  if (!part.id) return text
  const next = markdown.slice(0, part.start) + text.trimEnd() + markdown.slice(part.end)
  const check = locate(next, part.id)
  if (check?.start !== part.start || check.text !== text.trimEnd())
    throw Error('The new Markdown changes section boundaries. Edit the headings or code fences first.')
  return next
}
