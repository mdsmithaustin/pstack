import React from 'react'
import { chartExample } from './simulation.mjs'
import { Comparison } from './Comparison.jsx'
import { StartingPoint } from './StartingPoint.jsx'
import { FrameChange } from './FrameChange.jsx'
import { Poll } from './Poll.jsx'
import { ready, choice, active, json, replay, edgeText, probeSummary, revisionLabel } from './model.mjs'
import { variants, additionalChecks, firstDifference, experimentComparison, distinct, sweep, result } from './compare.mjs'
import { defaults } from './experiment.mjs'
import { caseFor } from './scenario.mjs'
import { canContinue } from './grilling.mjs'
import { Mark } from './Experiment.jsx'

export const OpenProposal = React.createContext(null)

export function Reference({ source, context, id }) {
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
          {figma.changed.filter(key => key !== id && ready(context.m).some(q => q.id === key)).map(key => (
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

function Screen({ screen, id, changed }) {
  const moment = changed ? screen.changed : screen
  const [action, tryAction] = React.useState(null)
  const result = action && (changed ? action.changedResult : action.result)
  const text = result || moment.message
  return (
    <div className="decision-screen" id={id}>
      <div aria-live="polite"><strong>{moment.status}</strong><div>{text}</div></div>
      {action ? (
        <button type="button" onClick={() => tryAction(null)}>← Back to example</button>
      ) : screen.actions.map((a, i) => (
        <button key={i} type="button" onClick={() => tryAction(a)}>{a.label}</button>
      ))}
    </div>
  )
}

function Agenda({ members, question, advance }) {
  return (
    <nav className="round-agenda" aria-label="This round">
      {members.map(item => {
        const label = item.picked ? item.prompt + ' · Answered · ' + (item.other ?? choice(item)) : item.prompt
        return (
          <button key={item.id} type="button" title={label} aria-label={item.id + ' · ' + label}
            aria-current={item === question ? 'step' : undefined} onClick={() => advance(item.id)}>
            {item.id}{item.picked && <span aria-hidden="true">✓</span>}
          </button>
        )
      })}
    </nav>
  )
}

function recommendationId(question, option) {
  return option === question.recommendation ? 'recommended-' + question.id : undefined
}

function OptionLabel({ question, option }) {
  const id = recommendationId(question, option)
  return (
    <span className="option-label">
      <span className="option-text">{option}</span>
      {id && <span className="recommendation-tag" id={id}>Recommended</span>}
    </span>
  )
}

function Advice({ question }) {
  return (
    <p className="stakes">
      {question.recommendation && <><strong>My recommendation</strong> · {question.recommendation}<br /></>}
      {question.why}
    </p>
  )
}

export function Interview({ context, streaming }) {
  const { m, saved, decision, focusQuestion, local, select, reset, queue, example, widgets, setWidgets } =
    context
  const qs = React.useMemo(() => ready(m), [m])
  const q = qs.find((item) => item.id === decision) || qs[0]
  const ids = context.grill?.ids.includes(q.id)
    ? context.grill.ids
    : context.earlierGroups.findLast((group) => group.includes(q.id))
  const members = ids
    ? qs.filter((item) => ids.includes(item.id))
    : qs.filter((item) => !context.earlierGroups.some((group) => group.includes(item.id)))
  const original = saved.questions.find((item) => item.id === q.id)
  const shared = streaming ? 'Preview' : context.hasProposal ? 'Shared proposal' : 'Shared draft'
  const editing = !original?.picked || original.answer !== q.answer || (q.answer === -1 && original.other !== q.other)
  const answerStatus = editing ? 'Local answer' : shared
  const prior = !streaming && context.hasProposal && context.followUp?.kind === 'manual'
    ? 'Sent for review'
    : shared
  const statusId = 'answer-status-' + q.id
  const models = React.useMemo(() => variants(m, q), [m, q])
  const [variation, vary] = React.useState(null)
  const current = context.illustrations?.[q.id]
  const scene = !context.textMode && (current ?? (context.chart && chartExample(q.id, context.chart.chart)))
  const { trials, tryExample } = context
  const sceneKey = scene?.kind && json(scene)
  const trial = trials[q.id]?.key === sceneKey ? trials[q.id] : undefined
  const changedScene = scene?.whatIf && variation === scene.basis
  const conversational = !!q.recommendation
  const exp = !scene && m.experiments.find((e) => e.id === q.compare)
  const source = caseFor(m, q, m.cases[example])
  const steps = React.useMemo(() => exp ? (source?.steps ?? []) : firstDifference(models, q), [models, exp, source, q])
  const rows = React.useMemo(() => steps ? models.map((model) => replay(model, steps).at(-1)) : [], [models, steps])
  const run = React.useMemo(() => exp && experimentComparison(models, exp, steps), [models, exp, steps])
  const inputs = exp ? { ...defaults(exp), ...widgets[exp.id] } : null
  const update = (patch) => setWidgets((old) => ({ ...old, [exp.id]: { ...inputs, ...patch } }))
  let views,
    formula,
    scans = [],
    presses = []
  if (exp) {
    try {
      views = run(inputs)
      formula = exp.formulas.find((f) => views.some((v) => v.values[f.name] !== views[0].values[f.name]))
      scans = exp.sliders.map((s) => sweep(s, inputs, run, Math.max(0, q.answer)))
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
  const sample = exp?.scenario?.samples[inputs.sample]
  const alternate = sample && inputs.sample !== exp.vars[0].value

  const outcomes = q.options.map((_, i) => (exp ? views?.[i].output : rows[i] && result(rows[i])))
  const unique = q.answer !== -1 && distinct(outcomes, q.answer)
  const { textMode, setTextMode, followUp } = context
  const [reason, setReason] = React.useState('')
  const reviewStatus = !local && followUp && (
    <>
      {followUp.restored?.length > 0 && (
        <details className="round-status restored">
          <summary>Updated {followUp.restored.length === 1 ? 'one example' : followUp.restored.length + ' examples'} from your answers</summary>
          {followUp.restored.map(({title,basedOn,additions}, i) => (
            <div key={i}>
              <strong>{title}</strong>
              {additions.map(({actor,action,event}, j) => <p key={j}>{actor} · {action} → {event}</p>)}
              {basedOn.map(id => <button key={id} className="link" onClick={() => advance(id)}>Revisit {id}</button>)}
            </div>
          ))}
        </details>
      )}
      {followUp.kind !== 'ask' && (
        <div className={'round-status ' + followUp.kind} aria-live="polite">
          <strong>
            {{
              pending: 'Checking this round',
              investigating: 'Checking · ' + followUp.subject,
              check: 'Queued for verification · ' + followUp.subject,
              retry: 'Review interrupted',
              changed: 'A saved outcome changed',
              manual: 'Answers sent for review',
              poll: 'Waiting for reviewer input',
              review: 'Ready for review',
            }[followUp.kind]}
          </strong>
          {followUp.kind !== 'manual' && (
            <div>{followUp.kind === 'lead' ? 'Answers saved for review.' : followUp.summary}</div>
          )}
          {followUp.examples?.map(title => {
            const c = m.cases.find(c => c.title === title && c.probe)
            return c && <div key={title}>
              <p>{probeSummary(m,c)}</p>
              <button className="link" onClick={() => advance(c.probe.question)}>Revisit {c.probe.question}</button>
            </div>
          })}
          {['retry','changed'].includes(followUp.kind) && (
            <button onClick={e => queue(e,'resume',undefined,true)}>
              {followUp.kind === 'retry' ? 'Try again' : 'Continue with these answers'}
            </button>
          )}
        </div>
      )}
    </>
  )
  const [review, showReview] = React.useState(false)
  const [suggest, write] = React.useState({})
  const [sent, submitted] = React.useState(null)
  const openProposal = React.useContext(OpenProposal)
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
      document.querySelector('.interview h2')?.focus({ preventScroll: true })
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
  const lastInRound = q === members.at(-1)
  const nextRound = !qs.some(item => item.answer === -1 && !item.other?.trim()) &&
    (complete || canContinue(m)) && (local || !followUp || followUp.kind === 'ask') && (
    <button type="button" className={textMode || lastInRound ? 'primary' : 'link'} disabled={streaming || sent?.answers}
      onClick={e => {
        queue(e, 'answers', undefined, true, reason)
        submitted({ answers: true })
      }}>
      {sent?.answers ? 'Sending…' : complete || (lastInRound && !textMode) ? 'Next round' : 'Next round · carry open questions'}
    </button>
  )
  const pin =
    q.answer !== -1 && source && steps && (boundary || unique) && (!exp || views)
      ? {
          question: q.id,
          example,
          inputs,
          ...(boundary ? { boundary: { variable: boundary.variable, left: boundary.left } } : {}),
        }
      : undefined
  const custom = q.other ?? suggest[q.id] ?? ''
  React.useEffect(() => {
    if (openProposal && review && sent?.review === context.round - 1 && !local &&
        context.hasProposal && !streaming && followUp?.kind === 'manual' &&
        qs.every(item => item.picked && !item.other)) openProposal()
    submitted(null)
  }, [context.round])
  React.useEffect(() => {
    if (!local) setReason('')
  }, [local])
  React.useEffect(() => {
    if (!complete) showReview(false)
  }, [complete])
  if (review && complete) {
    let extra = 0
    let unavailable
    if (pin && exp && !local && !context.hasProposal && !context.grill && !streaming) {
      try {
        extra = additionalChecks(m, pin).length
      } catch (error) {
        unavailable = error.message
      }
    }
    return (
      <div className="interview guided">
        <small>{local ? 'Your draft' : 'Workshop draft'}</small>
        <h2 tabIndex={-1}>Review your answers</h2>
        {qs.map((item, i) => (
          <div className="recap" key={item.id}>
            <span>{i + 1}</span>
            <div>
              {item.prompt}
              <strong>{choice(item)}</strong>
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
        {reviewStatus}
        {context.polls
          ?.filter((t) => !t.closed && !t.stale)
          .map((t) => (
            <button key={t.id} onClick={() => advance(t.card.id)}>
              Return to {t.card.id} poll
            </button>
          ))}
        {local ? (
          <label className="answer-reason">
            Why these choices? (optional)
            <textarea
              rows={2}
              maxLength={600}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="A constraint or reason the next round should respect"
            />
          </label>
        ) : (
          !reviewStatus && !extra && (
            <p>
              These answers are in the workshop. Use Review proposal to keep or discard a proposed revision.
            </p>
          )
        )}
        {unavailable && <p role="status">{unavailable}</p>}
        {extra > 0 && (
          <p>{boundary ? 'Check ' + boundary.label + '.' : 'Check this example.'} Your answer stays the same.</p>
        )}
        <div className="pager">
          <button onClick={() => advance(q.id)}>← Back</button>
          {extra > 0 && (
            <button
              className="primary"
              disabled={!!sent?.answers}
              onClick={(e) => {
                queue(e, 'answers', pin, true)
                submitted({ answers: true })
              }}
            >
              {sent?.answers ? 'Sending…' : extra === 1 ? 'Propose new check' : 'Propose new checks'}
            </button>
          )}
          {openProposal && !local && context.hasProposal && !streaming &&
            ['manual', 'review', 'lead'].includes(followUp?.kind) && (
            <button className="primary" onClick={openProposal}>Review in brief →</button>
          )}
          {local && (
            <button
              className="primary"
              disabled={streaming || sent?.answers}
              onClick={(e) => {
                queue(e, 'answers', include ? pin : undefined, true, reason)
                submitted({ answers: true, review: context.round })
              }}
            >
              {sent?.answers ? 'Sending…' : conversational ? 'Next round' : 'Send answers'}
            </button>
          )}
        </div>
      </div>
    )
  }
  const format = (
    <div className="format" role="group" aria-label="Interview format">
      <button aria-pressed={!textMode} onClick={() => setTextMode(false)}>
        Visual
      </button>
      <button aria-pressed={textMode} onClick={() => setTextMode(true)}>
        Text
      </button>
    </div>
  )
  if (textMode && members.length > 1) {
    const answered = members.filter((item) => item.picked).length
    const pending = qs.find((item) => !item.picked)
    return (
      <div className="interview guided text-mode">
        {reviewStatus}
        <div className="trail">
          {format}
          <small aria-live="polite">
            {answered} of {members.length} answered
          </small>
        </div>
        <h2 tabIndex={-1}>This round</h2>
        <p className="setting">
          Discuss any question in Conversation or answer several together. You can revise them before the next round.
        </p>
        {members.map((item) => (
          <article key={item.id} className="text-question" id={item.id}>
            <h4>
              {item.id} · {item.prompt}
            </h4>
            {item.situation && <p>{item.situation}</p>}
            <div className="outcomes" role="group" aria-label={item.id + ' choices'}>
              {item.options.map((option, i) => (
                <button
                  type="button"
                  className="pick"
                  key={i}
                  aria-label={String.fromCharCode(65 + i) + '. ' + option}
                  aria-describedby={recommendationId(item, option)}
                  aria-pressed={!!item.picked && item.answer === i}
                  disabled={streaming}
                  onClick={() => select(item.id, i)}
                >
                  <b>{String.fromCharCode(65 + i)}.</b> <OptionLabel question={item} option={option} />
                </button>
              ))}
              {!item.recommendation && <button
                type="button"
                className="pick"
                aria-pressed={item.answer === -1}
                disabled={streaming}
                onClick={() => select(item.id, -1, suggest[item.id] || '')}
              >
                Other
              </button>}
            </div>
            <Advice question={item} />
            {(item.recommendation || item.answer === -1) && (
              <textarea
                aria-label={item.id + ' your own answer'}
                maxLength={800}
                value={item.other ?? ''}
                disabled={streaming}
                placeholder="Or answer in your own words…"
                onChange={(e) => {
                  write({ ...suggest, [item.id]: e.target.value })
                  select(item.id, -1, e.target.value)
                }}
              />
            )}
            <button
              className="link"
              onClick={() => {
                setTextMode(false)
                advance(item.id)
              }}
            >
              View {item.id} visually
            </button>
          </article>
        ))}
        <div className="pager">
          {nextRound}
          <span>{pending ? 'Next · ' + pending.id : 'Ready to review this round.'}</span>
          <button
            className="primary"
            disabled={streaming || (pending && members.includes(pending))}
            onClick={() => advance(pending?.id)}
          >
            {pending ? 'Continue' : 'Review answers →'}
          </button>
        </div>
      </div>
    )
  }
  const effects = sample && !alternate ? outcomes.map((o, i) => rows[i]?.event || o) : outcomes
  const same = views?.length > 1 && effects.every((value) => value === effects[0])
  const drawings = !textMode && !exp?.scenario && views?.[0].drawing.length ? views.map((v) => v.drawing) : []
  const sharedDrawing = drawings.length > 1 && drawings.every((d) => json(d) === json(drawings[0]))
  function preview(drawing, label) {
    return (
      <svg viewBox="0 0 640 190" role="group" aria-label={label}>
        {drawing.map((shape, j) => (
          <Mark key={j} shape={shape} experiment={exp} state={inputs} update={update} />
        ))}
      </svg>
    )
  }
  const offerExample = conversational && !textMode && q.options.length > 1 && !exp
  const finishRound = lastInRound && nextRound
  const canNavigate = q.picked || (conversational && !!next)
  const nextLabel = next && qs.indexOf(next) < position ? 'Return to open ' + next.id : 'Next question →'
  const forward = (!finishRound || canNavigate) && (
    <button className={finishRound ? 'link' : 'primary'} disabled={streaming || !canNavigate}
      onClick={() => advance(next?.id)}>
      {!canNavigate ? 'Continue' : next ? nextLabel : 'Review answers →'}
    </button>
  )
  const cards = (
    <div className="outcomes" data-choices={q.options.length} role="group" aria-label="Choose your answer">
      {same && (
        <div id={'shared-' + q.id} aria-live="polite" className="tie">
          All options give the same result here · {effects[0]}
        </div>
      )}
      {q.options.map((option, i) => {
        const chosen = q.picked && i === q.answer
        const disabled = streaming || (!!exp && !views)
        const tied = !scene && !same && effects.some((value, j) => i !== j && value != null && value === effects[i])
        const proposed = !q.recommendation && original && !original.picked && original.options[original.answer] === option
        return (
          <div
            key={i}
            className="answer"
          >
            <button
              type="button"
              className="pick"
              aria-label={option}
              onClick={() => {select(q.id,i); saveExample(false)}}
              aria-describedby={[
                recommendationId(q, option),
                scene ? 'illustration-' + q.id + (scene.kind ? '' : '-' + i) : same ? 'shared-' + q.id : 'why-' + i,
                chosen && statusId,
              ].filter(Boolean).join(' ')}
              aria-pressed={!!chosen}
              disabled={disabled}
            >
              <i aria-hidden>{chosen ? '✓' : ''}</i>
              {textMode && <b>{String.fromCharCode(65 + i)}.</b>}
              <OptionLabel question={q} option={option} />
            </button>
            {!sharedDrawing && drawings[i] && preview(drawings[i], option + ' preview')}
            {scene?.screens ? (
              <Screen
                key={json([scene.basis, scene.screens[i], changedScene])}
                screen={scene.screens[i]}
                changed={changedScene}
                id={'illustration-' + q.id + '-' + i}
              />
            ) : !scene && !same && (
              <span id={'why-' + i} className="effect">
                {effects[i]}
              </span>
            )}
            {(chosen || proposed || tied) && (
              <small id={chosen ? statusId : undefined}>
                {[chosen ? answerStatus : proposed ? 'Suggested' : '', tied ? 'Same result' : '']
                  .filter(Boolean).join(' · ')}
              </small>
            )}
          </div>
        )
      })}
      <div className="answer other">
        {!conversational && (
          <button
            type="button"
            className="pick"
            aria-label="Other"
            aria-pressed={q.answer === -1}
            disabled={streaming}
            onClick={() => {
              select(q.id, -1, custom)
              saveExample(false)
            }}
          >
            <i aria-hidden>{q.answer === -1 ? '✓' : ''}</i> Other
          </button>
        )}
        {(conversational || q.answer === -1) && (
          <>
            <textarea
              disabled={streaming}
              autoFocus={!conversational}
              aria-label="Your own answer"
              aria-describedby={statusId}
              placeholder="Or answer in your own words…"
              value={q.answer === -1 ? custom : ''}
              rows={2}
              maxLength={800}
              onChange={(e) => {
                const value = e.target.value
                write({ ...suggest, [q.id]: value })
                select(q.id, -1, value)
              }}
            />
            <small id={q.answer === -1 ? statusId : undefined}>
              {q.answer === -1 && q.picked ? answerStatus : 'You can also discuss this in Conversation.'}
            </small>
          </>
        )}
      </div>
    </div>
  )
  return (
    <div className={'interview guided' + (textMode ? ' text-mode' : '')}>
      {reviewStatus}
      <div className="trail">
        {format}
        <small>Decisions · {q.id}</small>
        <span aria-live="polite">
          Question {members.indexOf(q) + 1} of {members.length}
        </span>
      </div>
      {context.polls
        ?.filter((t) => !t.closed && !t.stale && t.card.id !== q.id)
        .map((t) => (
          <button className="link" key={t.id} onClick={() => advance(t.card.id)}>
            Return to {t.card.id} poll
          </button>
        ))}
      {members.length > 1 && <Agenda members={members} question={q} advance={advance} />}
      <h2 tabIndex={-1} id={q.id}>
        {q.prompt}
      </h2>
      <StartingPoint point={context.startingPoints?.[q.id]} />
      {alternate ? (
        <p className="setting">{exp.scenario.input} · {sample.label}</p>
      ) : q.situation && <p className="setting">{q.situation}</p>}
      {q.reference && <Reference key={JSON.stringify([q.id, q.reference])} source={q.reference} context={context} id={q.id} />}
      {exp && !exp.sliders.length && !exp.buttons.length && <p className="setting">{exp.hint}</p>}
      {exp ? (
        !exp.scenario && (exp.sliders.length > 0 || exp.buttons.length > 0) && (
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
                        : String.fromCharCode(65 + Math.max(0, q.answer)) + ' differs'}{' '}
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
              {(!views || presses.length > 0 || exp.buttons.length > 0) && (
                <button onClick={() => update(defaults(exp))}>
                  {views ? 'Reset inputs' : 'Cannot calculate this input · Reset'}
                </button>
              )}
            </div>
          </div>
        )
      ) : steps ? (
        !q.situation && (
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
        )
      ) : !q.recommendation && (
        <p className="hint">
          No reachable difference in the modeled states, permissions or events. What example should separate
          these options?
        </p>
      )}
      {(scene || offerExample) && (
        <div className="example-heading">
          {scene && <h3>Example</h3>}
          {offerExample && (
            <button type="button" className="link" disabled={streaming}
              onClick={e => window.lavish.queuePrompt('Show another example for ' + q.id, {
                element: e.currentTarget, sendNow: true,
              })}>
              {scene ? 'Try a different example' : 'Ask for an example'}
            </button>
          )}
        </div>
      )}
      {scene?.kind && <Comparison
        key={sceneKey}
        scene={scene}
        state={trial ?? {}}
        update={(patch, action) => tryExample(scene, patch, action)}
      />}
      {scene?.screens && (
        <div className="experience-request" id={'illustration-' + q.id}>
          <span>{scene.request}</span>
          {scene.given && <span className="given">{scene.given}</span>}
          {scene.whatIf && (
            <button type="button" aria-pressed={!!changedScene} onClick={() => vary(changedScene ? null : scene.basis)}>
              {changedScene ? '← Original example' : scene.whatIf}
            </button>
          )}
          {changedScene && <strong>{scene.whatIf}</strong>}
        </div>
      )}
      {sharedDrawing && <div className="shared-preview">{preview(drawings[0], exp.title)}</div>}
      <h3 className="answer-label">Your answer</h3>
      {editing && original?.picked && (
        <div className="answer-prior">{prior} · {original.answer === -1 ? 'Other' : choice(original)}</div>
      )}
      {textMode && <div>Answer here or in Conversation.</div>}
      {scene?.screens && <div>Try each response below. Select a heading to answer.</div>}
      {cards}
      <Advice question={q} />
      {exp?.scenario && (
        <details key={q.id + '-samples'} className="more">
          <summary>Try another example · {exp.scenario.input}</summary>
          <div className="options samples" role="group" aria-label={exp.scenario.input}>
            {exp.scenario.samples.map((row, i) => (
              <button key={i} type="button" aria-pressed={i === inputs.sample} onClick={() => update({ sample: i })}>
                {row.label}
              </button>
            ))}
          </div>
        </details>
      )}
      <div className="pager question-nav">
        {previous && <button onClick={() => advance(previous.id)}>← Back</button>}
        <span aria-live="polite">
          {q.answer === -1 && !q.picked ? 'Enter your answer to continue.' :
            finishRound && !complete ? 'Open questions carry forward.' :
            members.filter(item => item.picked).length + ' of ' + members.length + ' answered'}
        </span>
        {finishRound || forward}
      </div>
      <div className="question-tools">
        {finishRound ? forward : nextRound}
        <Poll key={q.id} context={{...context, example: m.cases.indexOf(source)}} q={q} inputs={inputs} advance={advance} streaming={streaming} />
      </div>
      {local && <div className="reset-answers">
        <button className="link" onClick={() => { write({}); reset() }}>Reset all unsent answers</button>
        <span>Sent answers stay in the brief.</span>
      </div>}
      {source && <details key={q.id + '-info'} className="more">
        <summary>See the rules behind this example</summary>
        {exp && <p>Input example · {source.title}</p>}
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
      </details>}
      {m.cases
        .filter((c) => c.probe?.question === q.id)
        .map((c, i) => (
          <p key={i}>{probeSummary(m, c)}</p>
        ))}
    </div>
  )
}
