// A trial belongs to the tab. It never writes a question, answer, or brief field.
export function formats(scene) {
  const graph = scene.nodes || scene.kind === 'flow'
  const first = scene.kind === 'flow' ? ['States', 'Preview', 'Both'] :
    graph ? ['Both', 'Preview', 'States'] : ['Preview']
  return [...first, 'Trace', 'Plain text', 'Markdown', 'Code']
}

export function simulate(trial, patch, action) {
  if (patch.reset) return { option: trial.option, view: trial.view }
  if (patch.view || patch.option !== undefined) return { ...trial, ...patch }
  const events = trial.events || []
  const event = { action, patch }
  // Keep a field edit as a single action, not a log of every keystroke.
  const replace = (patch.input || patch.draft !== undefined) && events.at(-1)?.action === action
  return { ...trial, ...patch, events: [...(replace ? events.slice(0, -1) : events), event] }
}

const row = (label, value, detail) => ({ label, value, detail })
export function project(scene, state) {
  const path = scene.paths[state.option ?? 0]
  const input = (i, initial) => state.input?.[i] ?? initial
  const { step = 0, fired = false } = state
  if (scene.nodes) {
    const node = scene.nodes[step]
    const detail = (path.details?.[step] ?? node.detail)?.replace(/\{(\d+)\}/g, (match, i) =>
      scene.inputs?.[i] ? input(i, scene.inputs[i].value) : match)
    const rows = [row('Status', path.labels[step]), row('Situation', node.title, detail)]
    if (path.controls === 'separate') rows.push(row('Independent diagram', path.labels[state.sandbox ?? 0]))
    if (node.proposedBy) rows.push(row('From', node.proposedBy))
    if (node.delegatedTo) rows.push(row('Delegated to', node.delegatedTo))
    for (const [i, field] of (scene.inputs ?? []).entries()) rows.push(row(field.label, input(i, field.value)))
    return { rows, current: path.labels[step], ids: scene.nodes.map(n => n.id), edges: scene.edges, labels: path.labels }
  }
  if (scene.kind === 'flow') {
    const ids = path.states.map((_, i) => String(i))
    return {
      current: path.states[step].name, ids, labels: path.states.map(s => s.name),
      edges: scene.events.map((action, i) => ({ action, from: ids[i], to: ids[i + 1] })),
      rows: scene.fields.map((field, i) => row(field, path.states[step].values[i])),
    }
  }
  if (scene.kind === 'document') return {
    rows: scene.items.map((item, i) => row(item.title, path.marks[i].tag ?? path.marks[i].section, item.detail)),
  }
  if (scene.kind === 'layout') {
    const position = state.open || path.rest === 'visible' ? path[state.narrow === false ? 'wide' : 'narrow'] : path.rest
    return { position, rows: [row('Window', state.narrow === false ? 'Wide' : 'Narrow'),
      row(scene.panel, position), row('Draft', state.draft || 'Empty'), ...scene.rows] }
  }
  if (scene.kind === 'agenda') {
    const rows = scene.items.flatMap((item, i) => {
      const changed = fired && item.affected
      if (changed && path.treatment === 'remove') return []
      const status = changed && path.treatment === 'explain' ? 'Set aside' :
        changed && path.treatment === 'ask' ? 'Waiting' : item.status
      return [row((i + 1) + '. ' + item.title, status, changed ? path.reason : '')]
    })
    return { rows, message: fired ? path.reason : '' }
  }
  if (scene.kind === 'source') {
    const source = input(0, scene.value)
    const same = source === scene.other
    const use = same ? 'source' : path.use
    const text = use === 'hold' ? 'Paused until the sources agree' :
      path.template.replaceAll('{value}', () => use === 'other' ? scene.other : source)
    return { same, rows: [row(scene.source, source), row('Recorded answer', scene.other), row(scene.target, text)],
      message: same ? 'Sources match' : use === 'hold' ? 'Mismatch · paused' :
        'Mismatch · using ' + (use === 'source' ? scene.source : 'the recorded answer') }
  }
  if (scene.kind === 'diff') {
    const rows = scene.edits.map(({ label, before: original, after }, i) => {
      const before = input(i, original)
      const mode = before !== original && path.decisions[i] === 'apply' ? 'suggest' : path.decisions[i]
      const status = !fired ? 'Held' : mode === 'apply' ? 'Applied' : mode === 'drop' ? 'Dropped' :
        state.review?.[i] ?? 'Suggested'
      return { label, value: status === 'Applied' ? after : before, detail: status, before, after }
    })
    return { rows }
  }
  if (scene.kind === 'notice') {
    const count = state.count ?? 0
    const blocked = path.mode === 'block' && !!state.pending
    const show = blocked || (path.mode === 'once' && count === 1) || (path.mode === 'always' && count > 0)
    const message = show ? path.message : ''
    const result = (path.mode === 'block' ? state.allowed : count) ? scene.after : scene.before
    return { message, blocked, rows: [row('Result', result), row('Attempts', String(count)), row('Notice', message || 'None')] }
  }
}

export function history(scene, state) {
  const current = { option: state.option }
  return [{ action: 'Starting point', ...project(scene, current) },
    ...(state.events ?? []).map(({ action, patch }) => {
      Object.assign(current, patch)
      return { action, ...project(scene, current) }
    })]
}

export function displayRequest(text) {
  if (!/^(?:(?:please |can you |could you )?(?:show|give|switch|render|display|view) |.+[?]$)/i.test(text.trim())) return
  const match = /^(?:(?:please |can you |could you )?(?:show|give|switch|render|display|view)(?: me)?(?: (?:this|it|the example|the same thing))?(?: as| in| to)? (?:a |an |the )?)?(?:inline )?(markdown|md|code|plain text|trace|event history|state flow diagram|state ?chart|state machine|diagram|states|prototype|preview|both|visual)[.!? ]*$/i.exec(text.trim())
  if (!match) return
  const view = match[1].toLowerCase()
  if (['state flow diagram', 'statechart', 'state chart', 'state machine', 'diagram', 'states'].includes(view)) return 'States'
  if (['visual', 'preview', 'prototype'].includes(view)) return 'Preview'
  if (view === 'md') return 'Markdown'
  if (view === 'event history') return 'Trace'
  return view[0].toUpperCase() + view.slice(1)
}

export function chartExample(id, edges) {
  const names = [...new Set(edges.flatMap(e => [e.from, e.to]))]
  return {
    id, kind: 'machine', task: 'Explore the transitions in this working example.',
    nodes: names.map(name => ({ id:name, title:name })),
    edges, paths: [{ label:'Working example', labels:names }],
  }
}
