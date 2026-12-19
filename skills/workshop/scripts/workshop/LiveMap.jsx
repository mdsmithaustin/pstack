import React, { useState, useRef, useEffect } from 'react'
import { diagram, transitionGraph, active, choice } from './model.mjs'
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
        const fill = n === end ? '#214ee0' : path.has(n) ? '#edf2ff' : '#ffffff'
        const stroke = path.has(n) ? '#193887' : '#a4b5ce'
        return (
          'style s' +
          i +
          ' fill:' +
          fill +
          ',stroke:' +
          stroke +
          ',stroke-width:1.5px,color:' +
          (n === end ? '#ffffff' : '#162238')
        )
      })
      .join('\n')
  )
}
async function renderDiagram(graph) {
  const { svg } = await window.mermaid.render('liveFlow' + ++nextId, graph)
  const picture = new DOMParser().parseFromString(svg, 'image/svg+xml').documentElement
  if (picture.tagName !== 'svg') throw Error('Invalid graphic')
  // Lavish reserves .mermaid for the editable whiteboard container.
  picture.classList.remove('mermaid')
  return document.importNode(picture, true)
}

function useDiagram(graph) {
  const drawing = useRef()
  const [error, showError] = useState(false)
  useEffect(() => {
    let cancelled = false
    const render = async () => {
      try {
        if (!window.mermaid) return
        const picture = await renderDiagram(graph)
        if (cancelled) return
        drawing.current.replaceChildren(picture)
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
  return { drawing, error, showError }
}

export function ExampleChart({ ids, edges, labels, step }) {
  const names = new Map(ids.map((id, i) => [id, labels[i]]))
  const order = [...new Set([ids[0], ...edges.flatMap(e => [e.from, e.to])])]
  const graph = transitionGraph(ids[0], edges, names) +
    '\nstyle s' + order.indexOf(ids[step]) + ' fill:#183d6e,stroke:#183d6e,color:#ffffff'
  const { drawing, error } = useDiagram(graph)
  return <>
    <div ref={drawing} className="chart-picture" hidden={error} />
    {error && <ul>{edges.map((e, i) =>
      <li key={i}>{names.get(e.from)} → {e.action} → {names.get(e.to)}</li>)}</ul>}
  </>
}

export function LiveMap({ context, board, source, streaming }) {
  const { m, example, choose, rows, local } = context
  const sketch = useRef()
  const [open, setOpen] = useState(false)
  const [sketchSource, pin] = useState('')
  const { drawing, error, showError } = useDiagram(drawSource(m, rows))
  const current = diagram(m)
  useEffect(() => {
    if (!open || sketchSource) return
    const pre = document.createElement('pre')
    pre.className = 'mermaid'
    pre.textContent = source
    board.replaceChildren(pre)
    sketch.current.append(board)
    board.style.display = 'block'
    pin(source)
    renderDiagram(source).then((picture) => pre.replaceChildren(picture)).catch(() => showError(true))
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
          <p className="hint">Visited states have blue outlines. The last state is filled in cobalt.</p>
          <div className="options">
            {active(m).qs.map((q) => (
              <a key={q.id} href={'#' + q.id}>
                {q.id} · {choice(q)}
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
