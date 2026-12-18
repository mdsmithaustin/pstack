import React, { useContext, useMemo, useState } from 'react'
import { createLibrary, defineComponent, Renderer, useRenderNode } from '@openuidev/react-lang'
import { z } from 'zod/v4'
import { ready, choice, json } from './model.mjs'
import {
  designSpace,
  mentioned,
  compareFork,
  matches,
  describeRecord,
  trialStatus,
  currentEntry,
} from './ideas.mjs'

const Lab = React.createContext(null)
const letter = (i) => String.fromCharCode(65 + i)
function Option({ q, value, onChange, label = 'Try a different rule' }) {
  return (
    <div className="lab-options" aria-label={label} role="group">
      {q.options.map((o, i) => (
        <button key={i} type="button" aria-pressed={i === value} onClick={() => onChange(i)}>
          <b>{letter(i)}</b>
          {o}
        </button>
      ))}
    </div>
  )
}
function Capture({ kind, prompt, prefix }) {
  const { save, disabled } = useContext(Lab)
  const [text, set] = useState('')
  return (
    <div className="capture">
      <label>
        {prompt}
        <textarea value={text} onChange={(e) => set(e.target.value)} maxLength={500} rows={2} />
      </label>
      <button
        disabled={disabled || !text.trim()}
        onClick={(e) => save(e, { record: { kind, text: prefix.slice(0, 270) + ' · ' + text.trim() } })}
      >
        Save idea
      </button>
    </div>
  )
}
function Perspective() {
  const { space, q } = useContext(Lab)
  const [index, change] = useState(0)
  const example = space.paths[index] || space.paths[0]
  const actors = example.roles
  const [person, set] = useState('')
  const who = actors.includes(person) ? person : actors[0]
  return (
    <>
      <h2>Who feels the difference?</h2>
      <p>
        Follow a person or service across alternatives. Highlighted steps show actions or mentions in the
        trace. A mention alone cannot confirm that someone was notified.
      </p>
      {space.paths.length > 1 && (
        <label>
          Trace
          <select
            value={index}
            onChange={(e) => {
              change(+e.target.value)
              set('')
            }}
          >
            {space.paths.map((p, i) => (
              <option key={i} value={i}>
                {p.title}
              </option>
            ))}
          </select>
        </label>
      )}
      <div className="cast">
        {actors.map((a) => (
          <button key={a} aria-pressed={a === who} onClick={() => set(a)}>
            <i>{a.slice(0, 1)}</i>
            {a}
          </button>
        ))}
      </div>
      <div className="versions">
        {example.traces.map((t, i) => (
          <article key={i}>
            <strong>
              {letter(i)} · {q.options[i]}
            </strong>
            <ol>
              {t.map((r, j) => (
                <li key={j} className={r.actor === who || mentioned(r, who) ? 'spot' : ''}>
                  <small>
                    {r.actor} · {r.action}
                  </small>
                  <span>
                    {r.unresolved
                      ? 'Outcome unknown'
                      : r.allowed
                        ? r.event || r.to
                        : 'Blocked · no response modeled'}
                  </span>
                </li>
              ))}
            </ol>
            <p className="lens-result">
              {t.some((r) => r.actor === who)
                ? who + ' acts in this trace.'
                : t.some((r) => mentioned(r, who))
                  ? who + ' appears in the outcome. No action by ' + who + ' is modeled.'
                  : 'No step records what happens to ' + who + '.'}
            </p>
          </article>
        ))}
      </div>
      <Capture
        key={who + index}
        kind="perspective"
        prefix={example.title + ' · ' + who}
        prompt="Who else is affected, and what would they need to see?"
      />
    </>
  )
}
function Invert() {
  const { q, space, m } = useContext(Lab)
  const [index, set] = useState(q.answer === 0 ? 1 : 0)
  const delta = useMemo(() => compareFork(m, space.models[index]), [m, space, index])
  return (
    <>
      <h2>What breaks if we change one rule?</h2>
      <p>
        {q.picked ? 'Current answer' : 'Starting suggestion'} · {choice(q)}
      </p>
      <Option q={q} value={index} onChange={set} />
      <div className="impact-line">
        <b>
          {delta.changes.length} / {m.cases.length} traces change
        </b>
        <div className="segments" aria-hidden>
          {m.cases.map((c, i) => (
            <i className={delta.changes.some((d) => d.title === c.title) ? 'lit' : ''} key={i} />
          ))}
        </div>
      </div>
      {delta.hidden.map((v) => (
        <p key={v.id}>
          No longer applies · {v.id} {v.prompt}
        </p>
      ))}
      {delta.opened.map((v) => (
        <p key={v.id}>
          Newly relevant · {v.id} {v.prompt}
        </p>
      ))}
      {delta.changes.map((d, i) => (
        <article className="switch" key={i}>
          <strong>{d.title}</strong>
          <div>
            <small>First difference</small>
            {d.before}
          </div>
          <div>
            <small>With {letter(index)}</small>
            {d.after}
          </div>
        </article>
      ))}
      {!delta.changes.length && (
        <p>
          {index === q.answer
            ? 'Try another option to see its effects.'
            : 'The recorded steps look the same. What case would tell the alternatives apart?'}
        </p>
      )}
      <Capture
        key={index}
        kind="alternative"
        prompt="How could you keep the benefit while avoiding the cost?"
        prefix={'With ' + q.options[index]}
      />
    </>
  )
}
function Remix() {
  const { space, q, save, disabled, select, back } = useContext(Lab)
  const rows = space.samples
  const start = Math.max(0, q.answer)
  const [selections, set] = useState({})
  const picks = rows.map((_, i) => selections[i] ?? start)
  const equivalent = matches(rows, picks)

  const [exception, write] = useState('')
  const [extra, add] = useState('')
  const [outcome, choose] = useState('')
  const [replace, confirm] = useState(false)
  const targets = [...new Set(rows.flatMap((r) => r.outputs))]
  const novel = !!extra.trim() && !!outcome
  const incomplete = !!extra.trim() !== !!outcome
  const record = {
    kind: 'remix',
    input: space.input,
    rows: rows.map((r, i) => ({ situation: r.title, outcome: r.outputs[picks[i]] })),
    ...(novel && { proposal: { situation: extra.trim(), outcome } }),
    reason: exception.trim(),
  }
  const text = describeRecord(record)
  const long = text.length > 800
  return (
    <>
      <h2>{q.options.length === 2 ? 'Build a third option' : 'Build another option'}</h2>
      <p>Choose a result for each situation. Look for a simpler rule that gives the same results.</p>
      <div className="mix-map" aria-label="Situations and proposed results">
        {[...rows.map((r, i) => [r.title, r.outputs[picks[i]]]), ...(novel ? [[extra, outcome]] : [])].map(
          ([label, to], i) => (
            <div key={i} className={'route tone-' + (targets.indexOf(to) % 4)}>
              <span>{label}</span>
              <svg viewBox="0 0 100 18" preserveAspectRatio="none" aria-hidden>
                <circle cx="6" cy="9" r="4" />
                <path d="M6 9H92M84 3L92 9L84 15" fill="none" stroke="currentColor" strokeWidth="2" />
              </svg>
              <b>
                {i === rows.length ? 'Proposed · ' : ''}
                {to}
              </b>
            </div>
          ),
        )}
      </div>
      <div className="mix-band">
        <small>{space.input}</small>
        <button
          className="link"
          onClick={() => {
            set({})
            write('')
            add('')
            choose('')
          }}
        >
          Reset mix
        </button>
      </div>
      <div className="mix">
        {rows.map((row, i) => {
          const unique = [...new Set(row.outputs)]
          return (
            <div key={i}>
              <strong>{row.title}</strong>
              <div>
                {unique.length === 1 ? (
                  <span className="fixed">All options · {unique[0]}</span>
                ) : (
                  unique.map((out, j) => {
                    const index = row.outputs.indexOf(out)
                    return (
                      <button
                        key={j}
                        aria-label={row.title + ' · ' + out}
                        aria-pressed={out === row.outputs[picks[i]]}
                        onClick={() => set({ ...selections, [i]: index })}
                      >
                        <b
                          aria-hidden="true"
                          data-letter={row.outputs
                            .flatMap((v, k) => (v === out ? [letter(k)] : []))
                            .join('/')}
                        />
                        {out}
                      </button>
                    )
                  })
                )}
              </div>
            </div>
          )
        })}
      </div>
      <div className="new-row">
        <label>
          Invent a situation
          <input
            value={extra}
            maxLength={120}
            placeholder="What if …"
            onChange={(e) => add(e.target.value)}
          />
        </label>
        <label>
          Proposed result
          <select value={outcome} onChange={(e) => choose(e.target.value)}>
            <option value="">Choose a result</option>
            {targets.map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
        </label>
      </div>
      <div className="recipe" aria-live="polite">
        <small>
          {exception.trim() || novel
            ? 'New case to model'
            : equivalent.length
              ? 'Already covered'
              : 'New combination'}
        </small>
        <strong>
          {novel
            ? extra + ' → ' + outcome
            : exception.trim()
              ? exception
              : equivalent.length
                ? equivalent.map((i) => q.options[i]).join(' / ') + ' gives these results.'
                : 'No single option matches all these situations.'}
        </strong>
      </div>
      <label>
        What rule explains your mix?{' '}
        <input
          value={exception}
          maxLength={280}
          placeholder="When … then …"
          onChange={(e) => write(e.target.value)}
        />
      </label>
      {long && <p>Use a shorter description in Other. This comparison exceeds 800 characters.</p>}
      <div className="options">
        <button disabled={disabled || incomplete} onClick={(e) => save(e, { record })}>
          Save mix
        </button>
        <button
          className="primary"
          disabled={long || incomplete}
          onClick={() => {
            if (q.other && !replace) {
              confirm(true)
              return
            }
            select(q.id, -1, text)
            back()
          }}
        >
          {replace ? 'Replace my custom answer' : 'Draft as Other →'}
        </button>
        {replace && (
          <p>
            Your existing answer will be replaced locally. It says “{q.other}”{' '}
            <button className="link" onClick={() => confirm(false)}>
              Cancel
            </button>
          </p>
        )}
      </div>
      <p className="fine">Drafting changes your local answer. Review it in Decisions before sending.</p>
    </>
  )
}
function Predict() {
  const { q, space, disabled, save, plan } = useContext(Lab)
  const rows = space.samples
  const [index, set] = useState(() =>
    Math.max(
      0,
      rows.findIndex((r) => new Set(r.outputs).size > 1),
    ),
  )
  const [option, choose] = useState(Math.max(0, q.answer))
  const [guess, write] = useState('')
  const [visible, reveal] = useState(false)
  const sample = rows[index] || rows[0]
  const actual = sample.outputs[option]
  const prediction = {
    kind: 'prediction',
    option: q.options[option],
    situation: sample.title,
    expected: guess,
    actual,
  }
  const clear = () => {
    write('')
    reveal(false)
  }
  return (
    <>
      <h2>Predict before you peek</h2>
      <p>Hand this screen to a teammate. Ask what they expect before revealing the simulation.</p>
      <Option
        q={q}
        value={option}
        onChange={(i) => {
          choose(i)
          clear()
        }}
      />
      <div className="blind">
        <small>{space.input}</small>
        <strong>{sample.title}</strong>
        {rows.length > 1 && (
          <button
            className="link"
            onClick={() => {
              set((index + 1) % rows.length)
              clear()
            }}
          >
            Another case →
          </button>
        )}
        <label>
          What will happen?
          <textarea
            value={guess}
            disabled={visible}
            rows={2}
            maxLength={320}
            onChange={(e) => write(e.target.value)}
          />
        </label>
        {!visible ? (
          <button disabled={!guess.trim()} onClick={() => reveal(true)}>
            Reveal outcome
          </button>
        ) : (
          <>
            <div className="reveal">
              <small>Modeled result</small>
              <strong>{actual}</strong>
            </div>
            <div className="options">
              <button onClick={clear}>Try again</button>
              <button disabled={disabled} onClick={(e) => save(e, { record: prediction })}>
                Save comparison
              </button>
              <button
                className="primary"
                onClick={() => plan('Someone expects “' + guess.trim() + '” for ' + sample.title)}
              >
                Test this expectation →
              </button>
            </div>
          </>
        )}
      </div>
    </>
  )
}
function Observations({ item, index }) {
  const { save, disabled } = useContext(Lab)
  const t = item.record
  const [detail, set] = useState('')
  const { hits, total, review, done } = trialStatus(t)
  return (
    <article className="observations">
      <small>
        {t.who} · {total} of {t.size} recorded
      </small>
      <strong>{t.signal}</strong>
      <div className="meter" aria-hidden>
        <div style={{ width: (100 * hits) / t.size + '%' }} />
        <i style={{ left: (100 * t.threshold) / t.size + '%' }} />
      </div>
      <p aria-live="polite">
        {hits} seen · Revisit at {t.threshold} of {t.size}
      </p>
      {review && <strong className="flag">Threshold reached · Revisit {item.question}</strong>}
      {done && !review && <p>Trial complete. Threshold not reached.</p>}
      {t.observations.map((o, i) => (
        <p key={i}>
          {o.seen ? 'Seen' : 'Absent'} · {o.detail}
        </p>
      ))}
      {!done && (
        <>
          <label>
            What happened?
            <input value={detail} maxLength={400} onChange={(e) => set(e.target.value)} />
          </label>
          <div className="options">
            {[true, false].map((seen) => (
              <button
                key={String(seen)}
                disabled={disabled || !detail.trim()}
                onClick={(e) => save(e, { index, observation: { seen, detail } })}
              >
                {seen ? 'Observed' : 'Not observed'}
              </button>
            ))}
          </div>
        </>
      )}
    </article>
  )
}
function Field() {
  const { testSignal, save, disabled, trials } = useContext(Lab)
  const [who, person] = useState(''),
    [signal, watch] = useState(testSignal.slice(0, 400))
  const [size, sample] = useState(5),
    [threshold, limit] = useState(2)
  return (
    <>
      <h2>What would change your mind?</h2>
      <p>
        Test the riskiest assumption with real observations. Set the rule for revisiting this decision first.
      </p>

      <details open={!trials.length || !!testSignal}>
        <summary>Plan a field test</summary>
        <label>
          Who or what will you observe?
          <input
            value={who}
            maxLength={120}
            onChange={(e) => person(e.target.value)}
            placeholder="A participant, a service or an event"
          />
        </label>
        <label>
          Which visible signal would challenge this choice?
          <textarea value={signal} maxLength={400} rows={2} onChange={(e) => watch(e.target.value)} />
        </label>
        <div className="limits">
          <label>
            Revisit after <b>{threshold}</b> occurrences
            <input
              type="range"
              value={threshold}
              min={1}
              max={size}
              onChange={(e) => limit(+e.target.value)}
            />
          </label>
          <label>
            In <b>{size}</b> trials
            <input
              type="range"
              value={size}
              min={1}
              max={30}
              onChange={(e) => {
                sample(+e.target.value)
                limit(Math.min(threshold, +e.target.value))
              }}
            />
          </label>
        </div>
        <div className="segments" aria-hidden>
          {Array.from({ length: size }, (_, i) => (
            <i key={i} className={i < threshold ? 'lit' : ''} />
          ))}
        </div>
        <p>
          {signal.trim() || 'Signal'} · {threshold} of {size} triggers review. Your answer stays unchanged.
        </p>
        <button
          className="primary"
          disabled={disabled || !who.trim() || !signal.trim()}
          onClick={(e) =>
            save(e, { record: { kind: 'trial', who, signal, size, threshold, observations: [] } })
          }
        >
          Start field test
        </button>
      </details>
    </>
  )
}

const modes = { Perspective, Invert, Remix, Predict, Field }
const names = {
  Perspective: 'Through their eyes',
  Invert: 'Flip a choice',
  Remix: 'Mix outcomes',
  Predict: 'Blind test',
  Field: 'Field test',
}
const components = Object.entries(modes).map(([name, Panel]) =>
  defineComponent({
    name,
    props: z.object({ question: z.string() }),
    component: ({ props }) => {
      const { q } = useContext(Lab)
      return q.id === props.question ? <Panel /> : null
    },
  }),
)
const Study = defineComponent({
  name: 'Study',
  props: z.object({ index: z.number().int() }),
  component: ({ props }) => {
    const { trials } = useContext(Lab)
    const t = trials.find((item) => item.index === props.index)
    return t ? <Observations key={t.index + '-' + t.item.record.observations.length} {...t} /> : null
  },
})
const Board = defineComponent({
  name: 'Workbench',
  props: z.object({ items: z.array(z.union([...components, Study].map((c) => c.ref))) }),
  component: ({ props }) => {
    const render = useRenderNode()
    return props.items.map((node, i) => <React.Fragment key={i}>{render(node)}</React.Fragment>)
  },
})
const library = createLibrary({ root: 'Workbench', components: [Board, ...components, Study] })
function layout(question, selected, trials) {
  const cards = [selected + '(' + json(question) + ')']
  if (selected === 'Field') for (const t of trials) cards.push('Study(' + t.index + ')')
  const ids = cards.map((_, i) => 'part' + i)
  return ['root = Workbench([' + ids.join(',') + '])', ...cards.map((card, i) => ids[i] + ' = ' + card)].join(
    '\n',
  )
}
export function Notebook({ m }) {
  if (!m.notebook?.length) return null
  return (
    <div className="notebook">
      <h2>Experiment notebook</h2>
      {m.notebook.map((n, i) => (
        <article key={i}>
          <small>
            {n.question} · {n.record.kind} · {currentEntry(m, n) ? n.basis : 'Earlier draft · ' + n.basis}
          </small>
          <p>{describeRecord(n.record)}</p>
        </article>
      ))}
    </div>
  )
}
export function Ideas({ context, back, streaming }) {
  const { m, decision, focusQuestion, revision, local, select, round } = context
  const qs = ready(m)
  const q = qs.find((v) => v.id === decision) || qs[0]
  const space = useMemo(() => designSpace(m, q), [m, q])
  const available = Object.keys(modes).filter((k) =>
    k === 'Perspective'
      ? space.actors.length
      : k === 'Remix'
        ? space.samples.length > 0
        : k === 'Predict'
          ? space.samples.some((r) => new Set(r.outputs).size > 1)
          : true,
  )
  const trials = (m.notebook || []).flatMap((item, index) =>
    item.question === q.id && item.record.kind === 'trial' && currentEntry(m, item) ? [{ item, index }] : [],
  )
  const [seed, setSeed] = useState({})
  const testSignal = seed.id === q.id ? seed.text : ''
  const [mode, show] = useState('')
  const selected = available.includes(mode)
    ? mode
    : available.includes('Remix') && space.samples.length > 1
      ? 'Remix'
      : available[0]
  const [sending, sent] = useState()
  React.useEffect(() => {
    if (sending !== round) return
    const timer = setTimeout(() => sent(null), 12000)
    return () => clearTimeout(timer)
  }, [sending, round])
  const disabled = streaming || local || round === sending
  function save(e, payload) {
    if (disabled) return
    window.lavish.queuePrompt('Workshop / Save ' + q.id + ' experiment', {
      element: e.currentTarget,
      sendNow: true,
      queueKey: 'idea-' + q.id,
      data: { command: 'idea', key: revision, question: q.id, ...payload },
    })
    sent(round)
  }
  return (
    <section className="panel ideas" id="idea-lab">
      <div className="lab-head">
        <strong>Idea lab</strong>
        <button className="link" onClick={back}>
          Back to decisions →
        </button>
      </div>
      <label>
        Decision
        <select
          value={q.id}
          onChange={(e) => {
            focusQuestion(e.target.value)
            show('')
          }}
        >
          {qs.map((x) => (
            <option key={x.id} value={x.id}>
              {x.id} · {x.prompt}
            </option>
          ))}
        </select>
      </label>
      <p className="compact-prompt">{q.prompt}</p>
      <nav aria-label="Experiment type">
        {available.map((k) => (
          <button key={k} aria-pressed={k === selected} onClick={() => show(k)}>
            {names[k]}
          </button>
        ))}
      </nav>
      {local && <p>Previewing local choices. Send your answers before saving research.</p>}
      {sending !== undefined && context.pollMessage && <p role="alert">{context.pollMessage}</p>}
      {round === sending && <p role="status">Saving to the proposal…</p>}
      {sending !== undefined && round === sending + 1 && !context.pollMessage && (
        <p role="status">Saved to the experiment notebook.</p>
      )}
      <Lab.Provider
        value={{
          q,
          space,
          m,
          disabled,
          save,
          select,
          back,
          trials,
          testSignal,
          plan: (text) => {
            setSeed({ id: q.id, text })
            show('Field')
          },
        }}
      >
        <Renderer
          key={json([q.id, q.prompt, q.options, selected, space.samples.map((r) => [r.title, r.outputs])])}
          library={library}
          response={layout(q.id, selected, trials)}
          isStreaming={false}
        />
      </Lab.Provider>
      <details>
        <summary>Experiment notebook · {m.notebook?.length || 0}</summary>
        <Notebook m={m} />
        <p className="fine">
          Saved entries travel with the proposal. Keeping the draft includes them in the handoff.
        </p>
      </details>
    </section>
  )
}
