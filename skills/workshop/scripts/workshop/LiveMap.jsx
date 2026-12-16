import React, { useState, useRef, useEffect } from 'react'
import { diagram, active } from './model.mjs'
let nextId = 0
function drawSource(model, rows) {
  const nodes = [...new Set([model.start, ...active(model).edges.flatMap((e) => [e.from, e.to])])]
  const path = new Set([model.start, ...rows.map((e) => e.to)])
  const end = rows.at(-1).to
  return (
    diagram(model) +
    '\n' +
    nodes
      .map((n, i) => {
        const fill = n === end ? '#135d4f' : path.has(n) ? '#ddf2e6' : '#ffffff'
        const stroke = path.has(n) ? '#155e51' : '#a9bbb5'
        return (
          'style s' +
          i +
          ' fill:' +
          fill +
          ',stroke:' +
          stroke +
          ',stroke-width:1.5px,color:' +
          (n === end ? '#ffffff' : '#1b3434')
        )
      })
      .join('\n')
  )
}
export function LiveMap({ context, board, source, streaming }) {
  const { m, example, choose, rows, local } = context
  const drawing = useRef(),
    sketch = useRef()
  const [error, showError] = useState(false)
  const [open, setOpen] = useState(false)
  const [sketchSource, pin] = useState('')
  const graph = drawSource(m, rows)
  const current = diagram(m)
  useEffect(() => {
    let cancelled = false
    const render = async () => {
      try {
        if (!window.mermaid) return
        const { svg } = await window.mermaid.render('liveFlow' + ++nextId, graph)
        if (cancelled) return
        const picture = new DOMParser().parseFromString(svg, 'image/svg+xml').documentElement
        if (picture.tagName !== 'svg') throw Error('Invalid graphic')
        drawing.current.replaceChildren(document.importNode(picture, true))
        showError(false)
      } catch {
        if (!cancelled) showError(true)
      }
    }
    if (window.mermaid) render()
    else window.addEventListener('load', render, { once: true })
    return () => {
      cancelled = true
      window.removeEventListener('load', render)
    }
  }, [graph])
  useEffect(() => {
    if (!open || sketchSource) return
    const pre = document.createElement('pre')
    pre.className = 'mermaid'
    pre.textContent = source
    board.replaceChildren(pre)
    sketch.current.append(board)
    board.style.display = 'block'
    pin(source)
    window.mermaid.run({ nodes: [pre] }).catch(() => showError(true))
  }, [open, sketchSource, source, board])
  const edges = active(m).edges
  return (
    <>
      <div className="flow-layout">
        <div className="graph" ref={drawing} aria-label="Current state diagram" hidden={error} />
        {error && <p>Diagram unavailable. The current transitions are listed below.</p>}
        <div className="route">
          <small>{streaming ? 'Live revision' : local ? 'Your current answers' : 'Selected path'}</small>
          <label>
            Trace an example
            <select value={example} onChange={(ev) => choose(+ev.target.value)}>
              {m.cases.map((c, i) => (
                <option key={i} value={i}>
                  {c.title}
                </option>
              ))}
            </select>
          </label>
          <ol>
            {[m.start, ...rows.filter((e) => e.allowed).map((e) => e.to)].map((name, i) => (
              <li key={i}>{name}</li>
            ))}
          </ol>
          <p className="hint">Green marks the states visited. The final state is filled in dark green.</p>
          <div className="options">
            {active(m).qs.map((q) => (
              <a key={q.id} href={'#' + q.id}>
                {q.id} · {q.options[q.answer]}
              </a>
            ))}
          </div>
        </div>
      </div>
      <details>
        <summary>Allowed transitions · {edges.length}</summary>
        <ul>
          {edges.map((e, i) => (
            <li key={i}>
              {e.from} → {e.to} · {e.actor} / {e.action} · {e.event} {e.when && '(' + e.when + ')'}
            </li>
          ))}
        </ul>
      </details>
      <details onToggle={(ev) => setOpen(ev.currentTarget.open)} className="sketch">
        <summary>Sketch a change on the whiteboard</summary>
        <p className="hint">
          The diagram above follows your answers. This separate drawing starts from the last submitted design
          and keeps your annotations. Add a note, queue feedback and send it in Conversation.
        </p>
        {current !== (sketchSource || source) && (
          <p className="warning">
            The live diagram differs from this sketch. Your drawing has been preserved.
          </p>
        )}
        <div ref={sketch} />
      </details>
    </>
  )
}
