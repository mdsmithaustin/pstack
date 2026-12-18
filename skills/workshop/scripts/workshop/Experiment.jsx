import React from 'react'
import { compileExperiment, defaults, colors } from './experiment.mjs'
import { caseFor } from './scenario.mjs'
import { answers, choice } from './model.mjs'

export function Mark({ shape, experiment, update, state }) {
  const { kind, a } = shape
  const [x, y, w, h, c, lineWidth] = a
  switch (kind) {
    case 'line':
      return (
        <line x1={x} y1={y} x2={w} y2={h} stroke={colors[c]} strokeWidth={lineWidth} strokeLinecap="round" />
      )
    case 'circle':
      return <circle cx={x} cy={y} r={Math.max(0, w)} fill={colors[h]} />
    case 'rect':
      return <rect x={x} y={y} width={Math.max(0, w)} height={Math.max(0, h)} rx="5" fill={colors[c]} />
    case 'text':
      return (
        <text x={x} y={y} fill={h === 'grey' ? '#50637b' : colors[h]}>
          {String(w)}
        </text>
      )
    case 'handle': {
      const [, , variable, left, right, min, max, label] = a
      const slider = experiment.sliders.find((s) => s.variable === variable)
      const step = slider?.step || 1
      const move = (value) =>
        update({
          [variable]: Math.max(
            min,
            Math.min(max, +(min + step * Math.round((value - min) / step)).toFixed(5)),
          ),
        })
      const drag = (e) => {
        if (!e.currentTarget.hasPointerCapture(e.pointerId)) return
        const svg = e.currentTarget.ownerSVGElement
        const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.getScreenCTM().inverse())
        move(min + ((max - min) * (p.x - left)) / (right - left))
      }
      const keyboard = (e) => {
        if (['ArrowLeft', 'ArrowDown', 'ArrowRight', 'ArrowUp'].includes(e.key)) {
          e.preventDefault()
          move(state[variable] + (['ArrowLeft', 'ArrowDown'].includes(e.key) ? -step : step))
        }
      }
      return (
        <g
          className="knob"
          role="slider"
          aria-label={label}
          tabIndex={0}
          aria-valuenow={state[variable]}
          aria-valuetext={experiment.scenario?.samples[state[variable]]?.label}
          aria-valuemin={min}
          aria-valuemax={max}
          onKeyDown={keyboard}
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId)
          }}
          onPointerMove={drag}
        >
          <circle cx={x} cy={y} r={18} fill="transparent" />
          <circle cx={x} cy={y} r={10} fill={colors.cobalt} stroke="white" strokeWidth="2" />
          <path d={'M ' + (x - 2) + ' ' + (y - 4) + 'v8 m4 -8v8'} stroke="white" strokeWidth="1.5" />
        </g>
      )
    }
  }
}
export function Experiment({ experiment: e, context }) {
  const { m, rows, widgets, setWidgets, note } = context
  const owner = m.questions.find((q) => q.compare === e.id)
  const example = owner ? caseFor(m, owner, m.cases[context.example]) : m.cases[context.example]
  const initial = defaults(e),
    state = { ...initial, ...widgets[e.id] }
  const update = (patch) => setWidgets((current) => ({ ...current, [e.id]: { ...state, ...patch } }))
  let view
  try {
    view = compileExperiment(e, m.questions)(state, answers(m), rows)
  } catch {
    return (
      <p>
        This combination could not be calculated.{' '}
        <button onClick={() => update(initial)}>Reset experiment</button>
      </p>
    )
  }
  const share = (event) => {
    if (!window.lavish?.queuePrompt) return note('Open the live workshop to submit this example.')
    window.lavish.queuePrompt('Review this example from ' + e.title + ' with my note.', {
      element: event.currentTarget,
      queueKey: 'experiment-' + e.id,
      data: {
        experiment: e.id,
        inputs: state,
        answers: answers(m),
        example: example?.title,
        result: view.output,
      },
    })
    note('Example queued. Add a note in Conversation and send it to the lead.')
  }
  return (
    <div className="experiment">
      <p>{e.hint}</p>
      {owner && (
        <p>
          <strong>
            {owner.id} · {owner.picked ? 'Your answer' : 'Suggested'}
          </strong>{' '}
          · {choice(owner)}
        </p>
      )}
      {e.scenario && (
        <div className="options samples">
          {e.scenario.samples.map((row, i) => (
            <button key={i} aria-pressed={state.sample === i} onClick={() => update({ sample: i })}>
              {row.label}
            </button>
          ))}
        </div>
      )}
      <div className="bench">
        <div className="plot">
          {view.drawing.length > 0 && (
            <svg viewBox="0 0 640 190" aria-label={e.title}>
              {view.drawing.map((shape, i) => (
                <Mark key={i} shape={shape} experiment={e} state={state} update={update} />
              ))}
            </svg>
          )}
          <output aria-live="polite">{view.output}</output>
        </div>
        <div className="controls">
          {e.sliders.map((s) => (
            <label key={s.variable}>
              {s.label}
              <b>{s.readout ? String(view.values[s.readout]) : state[s.variable]}</b>
              <input
                type="range"
                min={s.min}
                max={s.max}
                step={s.step}
                value={state[s.variable]}
                onChange={(ev) => update({ [s.variable]: ev.target.valueAsNumber })}
              />
            </label>
          ))}
          <div className="options">
            {view.buttons.map((b, i) => (
              <button
                key={i}
                disabled={!b.enabled}
                onClick={() => {
                  try {
                    update(b.apply())
                  } catch {
                    note('This action is outside the supported range.')
                  }
                }}
              >
                {b.label}
              </button>
            ))}
          </div>
          <div className="options">
            <button className="primary" onClick={share}>
              Queue example for discussion
            </button>
            <button onClick={() => update(initial)}>Reset experiment</button>
          </div>
        </div>
      </div>
    </div>
  )
}
