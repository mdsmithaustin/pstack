import React from 'react'
import { FrameChange } from './FrameChange.jsx'
import { active, replay, edgeText, probeSummary, revisionLabel } from './model.mjs'
import { variants, firstDifference, experimentComparison, distinct, sweep, result } from './compare.mjs'
import { defaults } from './experiment.mjs'
import { Mark } from './Experiment.jsx'

function Reference({ source, context, id }) {
  const { figma, queue, round } = context
  const [submitted, setSubmitted] = React.useState()
  const before = figma?.previous[id]?.snapshot
  const checking = submitted === round
  const [preview, setPreview] = React.useState()
  const [error, setError] = React.useState('')
  React.useEffect(
    () => () => {
      if (preview) URL.revokeObjectURL(preview)
    },
    [preview],
  )
  const snapshot = source.snapshot
  const image = snapshot && 'references/' + snapshot.sha256 + '.png'
  function choose(event) {
    const file = event.target.files[0]
    if (!file) return
    event.target.value = ''
    const valid = file.type === 'image/png'
    setError(valid ? '' : 'Choose a PNG export.')
    setPreview(valid ? URL.createObjectURL(file) : undefined)
  }
  return (
    <div className="decision-reference">
      <strong>{source.label}</strong> · {revisionLabel(source.revision)}{' '}
      {source.url && (
        <a href={source.url} target="_blank" rel="noopener noreferrer">
          {snapshot ? 'Open in Figma' : 'Open source'} ↗
        </a>
      )}
      {figma?.ids.includes(id) && (
        <div className="figma-check">
          {figma.changed.filter(key => key !== id && active(context.m).qs.some(q => q.id === key)).map(key => (
            <button key={key} type="button" onClick={() => context.focusQuestion(key)}>Review {key} change →</button>
          ))}
          {figma.enabled && (
            <button type="button" disabled={checking} onClick={(e) => {
              setSubmitted(round)
              queue(e, 'figma', undefined, true)
            }}>{checking ? 'Checking Figma…' : 'Check Figma'}</button>
          )}
          <span role="status">
            {figma.error || (checking ? 'Reading linked frames…' :
              'Checked ' + new Date(figma.checked).toLocaleTimeString() + ' · ' + figma.message)}
          </span>
        </div>
      )}
      {before && snapshot && before.sha256 !== snapshot.sha256 && (
        <FrameChange before={before.sha256} after={snapshot.sha256} images={figma.images} url={source.url} />
      )}
      {figma?.changed.includes(id) && !context.local && (
        <div className="figma-check">
          <button type="button" onClick={(e) => queue(e, 'keep', undefined, true)}>Keep proposal as draft</button>
          <button type="button" onClick={(e) => queue(e, 'discard', undefined, true)}>Discard proposal</button>
        </div>
      )}
      {figma?.changed.includes(id) && before && before.sha256 === snapshot?.sha256 && (
        <p>Frame data changed. The captured image is identical.</p>
      )}
      {snapshot ? (
        <div className="frame-evidence">
          <a href={image} target="_blank" rel="noopener noreferrer" aria-label={'View saved image of ' + source.label}>
            <img src={image} alt={source.label} />
          </a>
          <div>
            <small>Captured {snapshot.observedAt.slice(0, 10)} · SHA-256 {snapshot.sha256.slice(0, 12)}</small>
            {snapshot.previous && (
              <p>Previous · {revisionLabel(snapshot.previous.revision)} · {snapshot.previous.sha256.slice(0, 12)}</p>
            )}
            {snapshot.evidence && (
              <p>Frame data · {snapshot.evidence.slice(0, 12)}
                {snapshot.previous && snapshot.previous.evidence !== snapshot.evidence && ' · Updated'}
              </p>
            )}
            {snapshot.facts.map((fact, i) => <p key={i}>{fact}</p>)}
            <a href={image} target="_blank" rel="noopener noreferrer">View saved image ↗</a>
          </div>
        </div>
      ) : (
        <details>
          <summary>Compare a local PNG</summary>
          <p>Use the export from this revision. The image stays in this tab and is omitted from the handoff.</p>
          <input aria-label="Reference PNG" type="file" accept="image/png" onChange={choose} />
          {error && <p role="alert">{error}</p>}
          {preview && (
            <>
              <button type="button" onClick={() => setPreview(undefined)}>
                Remove preview
              </button>
              <img
                src={preview}
                alt={source.label}
                onError={() => {
                  setPreview(undefined)
                  setError('Could not display this export.')
                }}
              />
            </>
          )}
        </details>
      )}
    </div>
  )
}

export function Interview({ context, streaming }) {
  const { m, saved, decision, focusQuestion, local, select, reset, queue, example, widgets, setWidgets } =
    context
  const { qs } = active(m)
  const q = qs.find((item) => item.id === decision) || qs[0]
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
  const [review, showReview] = React.useState(false)
  const [suggest, write] = React.useState({})
  const [sent, submitted] = React.useState(null)
  const [include, saveExample] = React.useState(false)
  const position = qs.indexOf(q)
  const previous = qs[position - 1]
  const next = qs[position + 1] || qs.find((item) => item !== q && !item.picked)
  const advance = (id) => {
    showReview(!id)
    saveExample(false)
    submitted(null)
    if (id) focusQuestion(id)
    requestAnimationFrame(() => {
      window.scrollTo(0, 0)
      document.querySelector('.interview h3')?.focus({ preventScroll: true })
    })
  }
  const boundary = scans
    .flatMap(({ slider, crossings, ticks }) =>
      crossings.map(([left, right]) => ({
        variable: slider.variable,
        left,
        right,
        label: [left, right].map((n) => ticks.find((t) => t.value === n).label).join(' and '),
        distance: Math.abs((left + right) / 2 - inputs[slider.variable]),
      })),
    )
    .sort((a, b) => a.distance - b.distance)[0]
  const complete = qs.every((item) => item.picked)
  const pin =
    steps && (boundary || unique) && (!exp || views) && m.cases.length <= (boundary ? 18 : 19)
      ? {
          question: q.id,
          example,
          inputs,
          ...(boundary ? { boundary: { variable: boundary.variable, left: boundary.left } } : {}),
        }
      : undefined
  const custom = suggest[q.id] || ''
  React.useEffect(() => {
    submitted(null)
  }, [context.round])
  const sendCustom = (event) => {
    if (!custom.trim()) return
    if (!window.lavish?.queuePrompt) return context.note('Open the live workshop to send your alternative.')
    window.lavish.queuePrompt(
      'For “' +
        q.prompt +
        '” I would answer “' +
        custom.trim() +
        '” Please show this as an alternative with its implications before I decide. Call out any new assumptions and leave them open for review.',
      { element: event.currentTarget, queueKey: 'idea-' + q.id, sendNow: true },
    )
    submitted({ idea: custom })
  }
  if (review && complete)
    return (
      <div className="interview guided">
        <small>{local ? 'Your draft' : 'Workshop draft'}</small>
        <h3 tabIndex={-1}>Review your answers</h3>
        {qs.map((item, i) => (
          <div className="recap" key={item.id}>
            <span>{i + 1}</span>
            <div>
              {item.prompt}
              <strong>{item.options[item.answer]}</strong>
            </div>
            <button onClick={() => advance(item.id)}>Change</button>
          </div>
        ))}
        {pin && local && (
          <label className="pin-control">
            <input type="checkbox" checked={include} onChange={(e) => saveExample(e.target.checked)} />
            {boundary
              ? 'Save both ' + boundary.label + ' to check future revisions.'
              : 'Save this example to check future revisions.'}
          </label>
        )}
        {local ? (
          <p>Send these choices to the workshop as a proposal. You can still revise them.</p>
        ) : (
          <p>
            These answers are in the workshop. Use Review proposal to keep or discard a proposed revision.
          </p>
        )}
        <div className="pager">
          <button onClick={() => advance(q.id)}>← Back</button>
          {local && (
            <button
              className="primary"
              disabled={streaming || sent?.answers}
              onClick={(e) => {
                queue(e, 'answers', include ? pin : undefined, true)
                submitted({ answers: true })
              }}
            >
              {sent?.answers ? 'Sending…' : 'Send answers'}
            </button>
          )}
        </div>
      </div>
    )
  const cards = (
    <div className="outcomes" role="group" aria-label="Choose your answer">
      {q.options.map((option, i) => {
        const chosen = q.picked && i === q.answer
        const disabled = streaming || (!!exp && !views)
        const view = views?.[i]
        const tie = outcomes.findIndex((value, j) => i !== j && value != null && value === outcomes[i])
        const proposed = original && !original.picked && original.options[original.answer] === option
        return (
          <div
            key={i}
            className="answer"
            onClick={(e) => {
              if (disabled || e.target.closest('.knob')) return
              select(q.id, i)
              saveExample(false)
            }}
          >
            <button
              type="button"
              className="pick"
              aria-label={option}
              aria-describedby={'why-' + i}
              aria-pressed={!!chosen}
              disabled={disabled}
            >
              <i aria-hidden>{chosen ? '✓' : ''}</i>
              {option}
            </button>
            {view?.drawing.length > 0 && (
              <svg viewBox="0 0 640 190" role="group" aria-label={option + ' preview'}>
                {view.drawing.map((shape, j) => (
                  <Mark key={j} shape={shape} experiment={exp} state={inputs} update={update} />
                ))}
              </svg>
            )}
            <span id={'why-' + i} className="effect">
              {outcomes[i]}
            </span>
            <small>
              {chosen ? 'Your answer' : proposed ? 'Suggested' : 'Alternative'}
              {tie >= 0 ? ' · Same result' : ''}
            </small>
          </div>
        )
      })}
    </div>
  )
  return (
    <div className="interview guided">
      <div className="trail">
        <small>Question {position + 1} · Simulation</small>
        {previous?.picked && <span>After “{previous.options[previous.answer]}”</span>}
      </div>
      <h3 tabIndex={-1} id={q.id}>
        {q.prompt}
      </h3>
      {q.reference && <Reference key={JSON.stringify([q.id, q.reference])} source={q.reference} context={context} id={q.id} />}
      {exp && !exp.sliders.length && !exp.buttons.length && <p className="setting">{exp.hint}</p>}
      <p className="stakes">
        <b>Why it matters</b> {q.why}
      </p>
      {exp ? (
        (exp.sliders.length > 0 || exp.buttons.length > 0) && (
          <div className="shared-inputs">
            <p>{exp.hint}</p>
            {scans.map(({ slider: s, ticks, partial }) => {
              const nearest = ticks
                .filter((t) => t.split !== null && t.split !== unique)
                .sort(
                  (a, b) => Math.abs(a.value - inputs[s.variable]) - Math.abs(b.value - inputs[s.variable]),
                )[0]
              const here = ticks.reduce((best, t) =>
                Math.abs(t.value - inputs[s.variable]) < Math.abs(best.value - inputs[s.variable]) ? t : best,
              )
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
        )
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
      <div className="answer-label">Choose your answer</div>
      {cards}
      <details key={q.id + '-idea'} className="other">
        <summary>I'd answer differently</summary>
        <textarea
          aria-label="Your own answer"
          placeholder="What should happen instead?"
          value={custom}
          maxLength={800}
          rows={2}
          onChange={(e) => write({ ...suggest, [q.id]: e.target.value })}
        />
        <button disabled={!custom.trim() || sent?.idea === custom || streaming} onClick={sendCustom}>
          {sent?.idea === custom ? 'Sent to Conversation' : 'Ask the agent to show my alternative'}
        </button>
      </details>
      <div className="pager">
        {previous && <button onClick={() => advance(previous.id)}>← Back</button>}
        <span aria-live="polite">
          {!q.picked
            ? 'Select a card to continue.'
            : next
              ? 'Next · ' + next.prompt
              : 'Ready to review this round.'}
        </span>
        <button className="primary" disabled={streaming || !q.picked} onClick={() => advance(next?.id)}>
          {!q.picked ? 'Continue' : next ? 'Next question →' : 'Review answers →'}
        </button>
      </div>
      <details key={q.id + '-info'} className="more">
        <summary>See the rules behind this example</summary>
        {exp && <p>Input example · {m.cases[example].title}</p>}
        {formula && (
          <code>
            {formula.name} = {formula.expression}
          </code>
        )}
        <ul>
          {[...active(m).edges, ...active(m).tasks]
            .filter((e) => e.when.split('&').includes(q.id + '=' + q.answer))
            .map((e, i) => (
              <li key={i}>{e.text || edgeText(e)}</li>
            ))}
        </ul>
        {local && <button onClick={reset}>Reset local answers</button>}
      </details>
      {m.cases
        .filter((c) => c.probe?.question === q.id)
        .map((c, i) => (
          <p key={i}>{probeSummary(m, c)}</p>
        ))}
    </div>
  )
}
