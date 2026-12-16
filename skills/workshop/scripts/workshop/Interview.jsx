import React from 'react'
import { active, replay, edgeText, probeSummary } from './model.mjs'
import { variants, firstDifference, experimentComparison, distinct, sweep, result } from './compare.mjs'
import { defaults } from './experiment.mjs'
import { Mark } from './Experiment.jsx'

export function Interview({ context, streaming }) {
  const { m, saved, decision, focusQuestion, local, select, reset, queue, example, widgets, setWidgets } =
    context
  const { qs } = active(m)
  const q = qs.find((item) => item.id === decision) || qs[0]
  const remaining = qs.filter((item) => !item.picked && item !== q)
  const pick =
    remaining.find((item) => item.when.split('&').some((term) => term.startsWith(q.id + '='))) || remaining[0]
  const original = saved.questions.find((item) => item.id === q.id)
  const models = variants(m, q)
  const exp = m.experiments.find((e) => e.id === q.compare)
  const steps = exp ? m.cases[example].steps : firstDifference(models, q)
  const rows = steps ? models.map((model) => replay(model, steps).at(-1)) : []
  const inputs = exp ? { ...defaults(exp), ...widgets[exp.id] } : null
  const update = (patch) => setWidgets((old) => ({ ...old, [exp.id]: { ...inputs, ...patch } }))
  let views,
    formula,
    scans = [],
    presses = []
  if (exp) {
    try {
      const run = experimentComparison(models, exp, steps)
      views = run(inputs)
      formula = exp.formulas.find((f) => views.some((v) => v.values[f.name] !== views[0].values[f.name]))
      scans = exp.sliders.map((s) => sweep(s, inputs, run, q.answer))
      presses = views[0].buttons.flatMap((b, i) => {
        if (!views.every((v) => v.buttons[i].enabled)) return []
        try {
          const changes = views.map((v) => v.buttons[i].apply())
          if (!changes.every((c) => JSON.stringify(c) === JSON.stringify(changes[0]))) return []
          return [{ label: b.label, patch: changes[0] }]
        } catch {
          return []
        }
      })
    } catch {
      views = null
    }
  }
  const same = views?.every((v) => v.output === views[0].output)

  const outcomes = q.options.map((_, i) => (exp ? views?.[i].output : rows[i] && result(rows[i])))
  const unique = distinct(outcomes, q.answer)
  const selected = qs.filter((item) => item.picked)
  const go = (id) => {
    focusQuestion(id)
    requestAnimationFrame(() => document.getElementById(id)?.focus({ preventScroll: false }))
  }
  const cards = (
    <div className={'outcomes' + (exp ? ' illustrated' : '')}>
      {q.options.map((option, i) => {
        const chosen = q.picked && i === q.answer
        const view = views?.[i]
        const tie = outcomes.findIndex((value, j) => i !== j && value != null && value === outcomes[i])
        return (
          <div key={i} className={'outcome-card' + (chosen ? ' chosen' : '')}>
            <div className="choice-head">
              <small>
                {String.fromCharCode(i + 65)}
                {chosen
                  ? ' · Your pick'
                  : original && !original.picked && original.options[original.answer] === option
                    ? ' · Proposed'
                    : ''}
              </small>
              {tie >= 0 && <span>Same result as {String.fromCharCode(65 + tie)}</span>}
            </div>
            {view?.drawing.length > 0 && (
              <svg viewBox="0 0 640 190" role="group" aria-label={option + ' preview'}>
                {view.drawing.map((shape, j) => (
                  <Mark key={j} shape={shape} experiment={exp} state={inputs} update={update} />
                ))}
              </svg>
            )}
            <button
              aria-label={option}
              aria-describedby={'outcome-' + i}
              aria-pressed={!!chosen}
              disabled={streaming || (!!exp && !views)}
              onClick={() => select(q.id, i)}
            >
              <strong id={'outcome-' + i}>{outcomes[i] ?? option}</strong>
              <span>
                {outcomes[i] != null ? option : ''} {chosen ? '✓' : '↗'}
              </span>
            </button>
          </div>
        )
      })}
    </div>
  )
  return (
    <div className="interview">
      <div className="question-nav">
        <small>
          {selected.length} of {qs.length} picked
        </small>
        {qs.map((item) => (
          <button
            key={item.id}
            aria-current={item === q ? 'step' : undefined}
            title={item.prompt}
            onClick={() => go(item.id)}
          >
            {item.picked ? '✓ ' : ''}
            {item.id}
          </button>
        ))}
        {qs.length > 3 && (
          <select aria-label="Browse decisions" value={q.id} onChange={(e) => go(e.target.value)}>
            {qs.map((item) => (
              <option value={item.id} key={item.id}>
                {item.id} · {item.prompt}
              </option>
            ))}
          </select>
        )}
      </div>
      <h3 tabIndex={-1} id={q.id}>
        {q.prompt}
      </h3>
      {exp ? (
        <div className="shared-inputs">
          <p>{exp.hint}</p>
          {scans.map(({ slider: s, ticks, crossings, partial }) => {
            const nearest = ticks
              .filter((t) => t.split !== null && t.split !== unique)
              .sort(
                (a, b) => Math.abs(a.value - inputs[s.variable]) - Math.abs(b.value - inputs[s.variable]),
              )[0]
            const here = ticks.reduce((best, t) =>
              Math.abs(t.value - inputs[s.variable]) < Math.abs(best.value - inputs[s.variable]) ? t : best,
            )
            const boundary = crossings
              .slice()
              .sort(
                (a, b) => Math.abs(a[0] + a[1] - 2 * here.value) - Math.abs(b[0] + b[1] - 2 * here.value),
              )[0]
            return (
              <div key={s.variable} className="sweep">
                <label>
                  {s.label} <strong>{here.label}</strong>
                  <input
                    type="range"
                    aria-label={s.label}
                    aria-valuetext={here.label}
                    min={s.min}
                    max={s.max}
                    step={s.step}
                    value={inputs[s.variable]}
                    onChange={(e) => update({ [s.variable]: e.target.valueAsNumber })}
                  />
                </label>
                <div className="ribbon" aria-label={'Sampled results for ' + s.label}>
                  {ticks.map((t) => (
                    <button
                      key={t.value}
                      tabIndex={-1}
                      className={t.split === null ? 'invalid' : t.split ? 'different' : 'tied'}
                      aria-current={t === here ? 'true' : undefined}
                      title={
                        s.label +
                        ' = ' +
                        t.label +
                        (t.split === null ? ' · unavailable' : t.split ? ' · distinct' : ' · tied')
                      }
                      onClick={() => update({ [s.variable]: t.value })}
                    />
                  ))}
                </div>
                <div className="ribbon-caption">
                  <span>{ticks[0].label}</span>
                  <span>
                    {partial ? 'Nearby range · ' : ''}
                    <i />{' '}
                    {q.options.length === 2
                      ? 'Different outcomes'
                      : String.fromCharCode(65 + q.answer) + ' differs'}{' '}
                    <i /> {q.options.length === 2 ? 'Same outcome' : 'Tied with another option'}
                  </span>
                  <span>{ticks.at(-1).label}</span>
                </div>
                <div className="options">
                  {nearest && (
                    <button className="link" onClick={() => update({ [s.variable]: nearest.value })}>
                      {unique ? 'Find a match' : 'Find a difference'} · {nearest.label}
                    </button>
                  )}
                  {boundary && q.picked && (
                    <button
                      disabled={streaming || m.cases.length > 18}
                      onClick={(e) =>
                        queue(e, 'answers', {
                          question: q.id,
                          example,
                          inputs,
                          boundary: { variable: s.variable, left: boundary[0] },
                        })
                      }
                    >
                      Queue both sides ·{' '}
                      {boundary.map((value) => ticks.find((t) => t.value === value).label).join(' / ')}
                    </button>
                  )}
                </div>
              </div>
            )
          })}
          <div className="options">
            {presses.map(({ label, patch }, i) => (
              <button key={i} onClick={() => update(patch)}>
                {label}
              </button>
            ))}
            {(!views || presses.length > 0) && (
              <button onClick={() => update(defaults(exp))}>
                {views ? 'Reset inputs' : 'Cannot calculate this input · Reset'}
              </button>
            )}
          </div>
        </div>
      ) : steps ? (
        <div className="fork-path">
          <span>{m.start}</span>
          {steps.map((s, i) => (
            <React.Fragment key={i}>
              <b>→</b>
              <span>
                <small>{s.actor}</small> {s.action}
              </span>
            </React.Fragment>
          ))}
        </div>
      ) : (
        <p className="hint">
          No reachable difference in the modeled states, permissions or events. What example should separate
          these options?
        </p>
      )}
      {same && (
        <p aria-live="polite" className="tie">
          All options give the same result here · {views[0].output}
        </p>
      )}
      {cards}
      <details>
        <summary>Why this matters</summary>
        <p>{q.why}</p>
        {exp && <p>Input example · {m.cases[example].title}</p>}
        {formula && (
          <code>
            {formula.name} = {formula.expression} ·{' '}
            {views.map((v) => String(v.values[formula.name])).join(' / ')}
          </code>
        )}
        <ul>
          {[...active(m).edges, ...active(m).tasks]
            .filter((e) => e.when.split('&').includes(q.id + '=' + q.answer))
            .map((e, i) => (
              <li key={i}>{e.text || edgeText(e)}</li>
            ))}
        </ul>
      </details>
      {q.picked && pick && (
        <button className="continue" onClick={() => go(pick.id)}>
          <small>Next · {pick.id}</small>
          <b>{pick.prompt} →</b>
        </button>
      )}
      <div className="options interview-actions">
        {local && (
          <button className="primary" disabled={streaming} onClick={(e) => queue(e, 'answers')}>
            Queue answers
          </button>
        )}
        {q.picked && steps && unique && (!exp || views) && (
          <button
            disabled={streaming || m.cases.length >= 20}
            onClick={(e) => queue(e, 'answers', { question: q.id, example, inputs })}
          >
            Queue with example
          </button>
        )}
        {local && (
          <button className="link" onClick={reset}>
            Reset
          </button>
        )}
      </div>
      {m.cases
        .filter((c) => c.probe?.question === q.id)
        .map((c, i) => (
          <p className="hint" key={i}>
            {probeSummary(m, c)}
          </p>
        ))}
    </div>
  )
}
