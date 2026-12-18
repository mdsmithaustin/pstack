import { OpenProposal } from './Interview.jsx'
import React, { useState, useContext, useEffect, useMemo, useRef } from 'react'
import { createLibrary, defineComponent, Renderer } from '@openuidev/react-lang'
import { z } from 'zod/v4'
import {
  Phone,
  Contract,
  Inputs,
  Choices,
  Trace,
  Solve,
  Compare,
  Teach,
  Break,
  Evidence,
  Predict,
} from './Labs.jsx'
import { Brief } from './Brief.jsx'
import { Ideas } from './Ideas.jsx'
import { Architecture } from './Architecture.jsx'
import { Sketch, Actors } from './Flow.jsx'
import { engine, briefs, route, describe, outcomes } from './policy.mjs'
import { active, answerDraft, answers, json, choice, ready } from './model.mjs'
const names = {
  arch: 'Call sequence',
  screen: 'Buyer preview',
  flow: 'Role play',
  sdk: 'Contract lab',
  why: 'Explain result',
  solve: 'Work backward',
  compare: 'Compare policies',
  teach: 'Teach by example',
  probe: 'Find counterexamples',
  evidence: 'Compare records',
  predict: 'Test agreement',
  sketch: 'Design a flow',
  modules: 'Explore scenarios',
  ideas: 'Idea lab',
}
const tools = {
  arch: Architecture,
  screen: Phone,
  flow: Actors,
  sdk: Contract,
  why: Trace,
  solve: Solve,
  compare: Compare,
  teach: Teach,
  probe: Break,
  evidence: Evidence,
  predict: Predict,
  sketch: Sketch,
}
const Work = React.createContext(null)
const panels = Object.entries(tools).map(([name, Body]) =>
  defineComponent({
    name: 'Studio' + name,
    props: z.object({ version: z.string() }),
    component: () => <Body {...useContext(Work)} />,
  }),
)
const library = createLibrary({ root: 'Studioscreen', components: panels })
const prompts = {
  arch: ['What should we inspect?', ['Call order', 'Pressure tests', 'Ownership'], ['arch', 'arch', 'arch']],
  screen: [
    'What still needs a decision?',
    ['Buyer experience', 'Refund policy', 'Edge cases'],
    ['screen', 'compare', 'probe'],
  ],
  flow: [
    'What should we investigate?',
    ['Who can act', 'Event ordering', 'Missing step'],
    ['flow', 'CancellationRace', 'sketch'],
  ],
  sdk: [
    'What’s most uncertain?',
    ['Response shape', 'Existing clients', 'Expected behavior'],
    ['sdk', 'evidence', 'teach'],
  ],
  ask: [
    'What are you trying to settle?',
    ['What people see', 'How work moves', 'What callers receive', 'Service boundaries'],
    ['screen', 'flow', 'sdk', 'arch'],
  ],
}
const related = {
  arch: ['Map', 'sketch'],
  screen: ['why', 'solve', 'compare', 'Interview'],
  flow: ['arch', 'Map', 'Permissions', 'sketch', 'Replay'],
  sdk: ['why', 'teach', 'evidence', 'predict'],
  compare: ['solve', 'teach', 'probe'],
  why: ['solve', 'Interview', 'compare'],
  probe: ['teach', 'predict'],
  teach: ['compare', 'predict'],
  evidence: ['why', 'probe'],
  sketch: ['flow', 'Map'],
  solve: ['compare', 'why'],
  predict: ['teach', 'why'],
}
function save(value, file) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' }))
  const a = document.createElement('a')
  a.href = url
  a.download = file + '.json'
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 3000)
}
const init = Object.fromEntries(
  Object.entries(briefs).map(([k, [, spec, question]]) => [k, { spec, question }]),
)
export function Canvas({ resume, context, data, download, labels, status, update, dismiss, renderView, children }) {
  const ctx = useContext(context),
    { m, widgets, setWidgets, select, queue, local, note } = ctx
  const [s, setState] = useState(() =>
    m.returnsLab ? init.arch : { spec: data.brief, question: m.title, refund: !m.delivery },
  )
  const change = (patch) => setState((current) => ({ ...current, ...patch }))
  const [config, configure] = useState(false),
    [menu, show] = useState(false)
  const [draft, edit] = useState(init.screen)
  const [writing, write] = useState(
    !!(resume?.draft || resume?.grill) || (m.focus === 'Brief' && !(resume?.interview && m.questions.length)),
  )
  const [initial, start] = useState('')
  const [selection, mark] = useState('')
  const [artifact, setArtifact] = useState()
  function openBrief(panel = '') {
    const exp = m.experiments.find((e) => e.id === view)
    setArtifact(panel === 'notes' && exp ? {
      artifact: exp.id,
      inputs: { ...Object.fromEntries(exp.vars.map(({ name, value }) => [name, value])), ...widgets[exp.id] },
    } : undefined)
    configure(false)
    show(false)
    inspect(false)
    start(panel)
    write(true)
    window.scrollTo(0, 0)
  }
  useEffect(() => {
    if (data.frameReview) openBrief('review')
  }, [data.frameReview])
  const [review, inspect] = useState(false)
  const home = route(s.spec, s.question)
  useEffect(() => {
    function followLink() {
      if (m.questions.some((q) => location.hash === "#" + q.id)) {
        write(false)
        ctx.focusQuestion(location.hash.slice(1))
        change({ view: 'Interview' })
        requestAnimationFrame(() => document.getElementById(location.hash.slice(1))?.scrollIntoView())
      }
    }
    window.addEventListener('hashchange', followLink)
    return () => window.removeEventListener('hashchange', followLink)
  }, [])
  const demo = m.returnsLab
  const mode = demo ? home.id : 'ask'
  const [question, choices, targets] = prompts[mode]
  const focus = demo ? targets[s.answer ?? 0] : m.focus,
    all = demo
      ? { ...names, ...labels }
      : {
          ...labels,
          ...(m.cases.length && { flow: names.flow }),
          modules: names.modules,
          ...(m.cases.length && m.questions.length && { ideas: names.ideas }),
          ...(m.architecture.length || m.delivery ? { arch: names.arch } : {}),
        }
  const view =
    s.view && Object.hasOwn(all, s.view)
      ? s.view
      : demo && mode === 'ask' && s.answer == null
        ? 'ask'
        : all[focus]
          ? focus
          : resume?.interview && all.Interview ? 'Interview' : m.focus
  const go = (view) => {
    write(false)
    change({ view })
    show(false)
    configure(false)
    inspect(false)
    window.scrollTo(0, 0)
  }
  function setup(v) {
    change({ ...v, answer: null, view: null })
    configure(false)
    show(false)
    inspect(false)
  }
  const logic = useMemo(() => (demo ? engine(m) : {}), [m])
  const baseline = useMemo(() => (demo ? engine(data.base) : {}), [data.base])
  const raw = widgets.ReturnEligibility || {}
  const p = {
    ...logic.policy,
    ...Object.fromEntries(
      ['returnWindow', 'finalWindow', 'latePolicy'].filter((k) => raw[k] != null).map((k) => [k, raw[k]]),
    ),
  }
  p.finalWindow = Math.max(p.returnWindow, p.finalWindow)
  const x = { day: raw.daysSinceDelivery ?? 35, item: (raw.opened || 0) + 2 * (raw.damaged || 0) }
  function updateInputs(patch) {
    setWidgets((old) => ({ ...old, ReturnEligibility: { ...old.ReturnEligibility, ...patch } }))
  }
  function setX({ day, item }) {
    updateInputs({ daysSinceDelivery: day, opened: item % 2, damaged: +(item >= 2) })
  }
  function apply({ openedRule, ...rest }) {
    updateInputs(rest)
    if (openedRule !== p.openedRule) select('Q4', openedRule)
  }
  const props = { ...ctx, ...logic, baseline, renderView, p, x, setX, apply, s, change, go }
  const info = {
    title: writing ? 'Working brief' : all[view],
    revision: data.key,
    ...(writing && selection && data.brief.includes(selection) && { passage: selection }),
    ...(demo ? { spec: s.spec, policy: p, order: x } : {}),
    focus: writing ? 'Brief' : demo ? choices[s.answer ?? 0] : view,
    ...(widgets[view] && { inputs: widgets[view] }),
    ...(writing || view === 'Interview' || view === 'ideas'
      ? {
          question: writing ? (ctx.questionId || ctx.decision || m.sources?.[0]?.id || 'Brief') : ctx.decision,
          inputs: widgets[m.questions.find((q) => q.id === ctx.decision)?.compare],
          example: m.cases[ctx.example]?.title,
        }
      : {}),
    ...(view === 'Interview' && !writing && {
      focused: !ctx.textMode && ctx.decision,
      tab: ctx.tab,
    }),
    local,
    answers: answers(m),
    role: s.actor,
    actions: s.trail?.slice(-5),
    contract: s.contract,
    architecture:
      view === 'arch'
        ? {
            surface: s.refund ? 'architecture alternatives' : 'delivery sequence',
            delivery: s.refund
              ? undefined
              : s.delivery?.base === JSON.stringify(m.delivery)
                ? s.delivery.value
                : m.delivery,
            guarantee: s.guarantee ?? m.guarantee,
            selected: s.shape ?? 0,
            step: (s.step ?? 2) + 1,
            timeoutStep: (s.fault ?? -1) + 1,
            localEdits: !!Object.keys(s.variants || {}).length,
          }
        : undefined,
  }
  useEffect(() => {
    window.parent.postMessage(
      {
        type: 'alignment-focus',
        focus: json(info),
        draft: local ? answerDraft(m) : undefined,
        artifact_load_token: new URLSearchParams(location.search).get('artifact_load_token'),
      },
      location.origin,
    )
  }, [json(info), m, local])
  const available = useMemo(() => ready(m), [m])
  const owners = (e) => available.filter((q) => q.compare === e.id)
  const scenarios = m.experiments.filter(
    (e) => owners(e).length || !m.questions.some((q) => q.compare === e.id),
  )
  const experiment = scenarios.find((e) => e.id === view)
  const revisit = (id) => {
    ctx.focusQuestion(id)
    go('Interview')
  }
  const changed = ['arch', 'delivery', ...Object.keys(labels)].filter((k) =>
    data.changed.includes(k.toLowerCase()),
  )
  const prev = useRef(data.rounds.length)
  useEffect(() => {
    if (data.streaming || prev.current === data.rounds.length) return
    prev.current = data.rounds.length
    if (writing || view === 'Interview') return
    const fresh = m.experiments.find(
      (e) => changed.includes(e.id) && !data.base.experiments.some((b) => b.id === e.id),
    )
    if (fresh) go(fresh.id)
    else if (all.arch && (changed.includes('arch') || changed.includes('delivery'))) {
      change({ refund: !changed.includes('delivery') })
      go('arch')
    }
  }, [data.rounds.length, data.streaming])
  const hasInputs = ['why', 'solve', 'compare', 'teach', 'probe', 'sdk', 'evidence'].includes(view)
  async function reuse(e) {
    const f = e.target.files[0]
    if (!f) return
    try {
      if (f.size > 64000) throw Error()
      const module = JSON.parse(await f.text())
      if (
        module.scenario ||
        m.experiments.some((e) => e.scenario && e.id === module.id) ||
        !/^[A-Z][A-Za-z0-9]{1,35}$/.test(module.id) ||
        !Array.isArray(module.vars)
      )
        throw Error()
      const { check } = await import('./patches.mjs')
      check({ ...m, experiments: [...m.experiments.filter((x) => x.id !== module.id), module] })
      change({ imported: module })
    } catch {
      note('This definition does not fit the current experiment or interview format.')
    }
    e.target.value = ''
  }
  const jump = (id) => (
    <button key={id} className="jump" aria-pressed={view === id} onClick={() => go(id)}>
      {all[id]}
    </button>
  )
  const queueFocus = (e) => {
    window.lavish.queuePrompt(
      'Apply these local interview answers and eligibility defaults to the working proposal. ' +
        json({ policy: p, answers: answers(m) }),
      { element: e.currentTarget, queueKey: 'local-rules' },
    )
    note('Local choices queued. Use Send to Agent in Conversation.')
  }
  const Title = !demo && ['Interview', 'ideas'].includes(view) ? 'h1' : 'strong'
  const canvas = !writing && (
    <>
      <header id="top">
        <Title>
          <b className="mark">↗</b>{' '}
          {demo ? 'Design lab' : ['Interview', 'ideas'].includes(view) ? m.title : 'Working spec'}
        </Title>
        <div className="options">
          <a href="walkthrough.html" target="_blank" rel="noopener noreferrer">Walkthrough ↗</a>
          <button onClick={() => openBrief()}>Edit brief</button>
          <button onClick={() => openBrief('notes')}>Sticky notes</button>
          {demo && (
            <button
              onClick={() => {
                edit({ spec: s.spec, question: s.question })
                configure(!config)
                show(false)
              }}
              aria-expanded={config}
            >
              Choose canvas
            </button>
          )}
          {all.ideas && view !== 'ideas' && (
            <button onClick={() => go('ideas')}>
              Idea lab
            </button>
          )}
          {scenarios.length > 0 && view === 'Interview' && (
            <button type="button" onClick={() => go('modules')}>
              Explore scenarios
            </button>
          )}
          <button
            onClick={() => {
              show(!menu)
              configure(false)
            }}
            aria-expanded={menu}
          >
            All tools {menu ? '−' : '+'}
          </button>
          <button className={data.draft ? 'primary' : ''} onClick={() => inspect(!review)}>
            Review {data.draft ? 'proposal' : 'spec'}
          </button>
        </div>
      </header>
      {config && (
        <div className="tray">
          <small>Describe the decision to explore</small>
          <label>
            Brief
            <textarea
              maxLength={600}
              rows="2"
              value={draft.spec}
              onChange={(e) => edit({ ...draft, spec: e.target.value })}
            />
          </label>
          <label>
            Open question
            <input
              value={draft.question}
              maxLength={250}
              onChange={(e) => edit({ ...draft, question: e.target.value })}
            />
          </label>
          <div className="options">
            {demo && (
              <button className="primary" onClick={() => setup(draft)}>
                Choose a canvas
              </button>
            )}
            <button
              onClick={(e) => {
                window.lavish.queuePrompt(
                  'Use this brief and open question to propose ' +
                    (!demo
                      ? 'a revision to this design'
                      : route(draft.spec, draft.question).id === 'arch'
                        ? s.refund
                          ? 'two architecture sequences in /architecture'
                          : 'a delivery sequence in /delivery when the scenario fits, otherwise two alternatives in /architecture'
                        : 'an independent interactive experiment') +
                    '. Brief: ' +
                    draft.spec +
                    ' Open question: ' +
                    draft.question,
                  { element: e.currentTarget, sendNow: true },
                )
                if (demo) setup(draft)
                else configure(false)
              }}
            >
              Send brief to design lead
            </button>
          </div>
          {demo && <p>Choose a canvas previews this order case locally.</p>}
        </div>
      )}
      {menu && (
        <div className="tray">
          <small>Explore the design</small>
          <details>
            <summary>Read the brief</summary>
            <p>{data.brief}</p>
            {data.context?.goal && <p>{data.context.goal}</p>}
            {['facts', 'constraints', 'decisions', 'openQuestions'].map(
              (k) =>
                data.context?.[k]?.length > 0 && (
                  <div key={k}>
                    <b>
                      {
                        {
                          facts: 'Facts',
                          constraints: 'Constraints',
                          decisions: 'Prior decisions',
                          openQuestions: 'Original questions',
                        }[k]
                      }
                    </b>
                    <ul>
                      {data.context[k].map((v, i) => (
                        <li key={i}>{v}</li>
                      ))}
                    </ul>
                  </div>
                ),
            )}
          </details>
          {(demo
            ? [
                [
                  'Returns',
                  ['screen', 'why', 'solve', 'compare', 'teach', 'probe', 'evidence', 'predict'],
                ],
                [
                  'System',
                  [
                    'arch',
                    'flow',
                    'sdk',
                    'sketch',
                    'Interview',
                    'Map',
                    'Replay',
                    'Records',
                    'Permissions',
                    'Work',
                  ],
                ],
                ['Scenarios', ['modules', ...scenarios.map((e) => e.id)]],
              ]
            : [
                [
                  'Design',
                  Object.keys(all).filter(
                    (id) =>
                      !m.experiments.some((e) => e.id === id) && (id !== 'modules' || scenarios.length),
                  ),
                ],
              ]
          ).map(([title, ids]) => (
            <div key={title}>
              <h3>{title}</h3>
              <div className="options">{ids.map(jump)}</div>
            </div>
          ))}
        </div>
      )}
      {review && (
        <div className="tray">
          <small>{data.label} · design exercise only</small>
          <h2>{m.title}</h2>
          <button onClick={() => openBrief('handoff')}>Final brief ↗</button>
          {data.briefEdit && (
            <div className="word-change">
              <del>{data.briefEdit.before}</del>
              <ins>{data.briefEdit.after}</ins>
              <p>{data.briefEdit.reason}</p>
            </div>
          )}
          {view !== 'Interview' && <p>{m.summary}</p>}
          <div className="options">
            {demo ? (
              <button onClick={queueFocus}>Queue local choices</button>
            ) : (
              local && (
                <button disabled={data.streaming} onClick={(e) => queue(e, 'answers')}>
                  Queue answers
                </button>
              )
            )}
            {data.draft && !data.streaming && (
              <>
                <button onClick={(e) => queue(e, 'keep')}>Queue keep proposal</button>
                <button onClick={(e) => queue(e, 'discard')}>Queue discard</button>
              </>
            )}
            <button onClick={download}>Download spec ↓</button>
            <button
              onClick={() =>
                save(
                  {
                    ...info,
                    delivery:
                      s.delivery?.base === JSON.stringify(m.delivery) ? s.delivery.value : m.delivery,
                    sequences: m.architecture.map((v, i) =>
                      s.variants?.[i]?.base === JSON.stringify(v) ? s.variants[i].value : v,
                    ),
                    notebook: m.notebook,
                    tests: s.tests,
                    examples: s.lessons,
                    alternatives: s.forks,
                    sketch: s.sketch,
                    agreement: s.round?.b ? s.round : null,
                  },
                  'workshop-observations',
                )
              }
            >
              Download exercise ↓
            </button>
          </div>
          <p>
            Spec includes the current model and interview. The exercise keeps local inputs and tests. Use
            Conversation to submit queued choices. Send keep or discard separately.
          </p>
          {children}
          <a href="NOTICE.txt" download>
            Open source notices
          </a>
          <details>
            <summary>Feedback history · {data.log.length}</summary>
            {data.log.map((r, i) => (
              <p key={i}>
                {r.rev} / {r.uid} · {r.verdict} · {r.reason}
              </p>
            ))}
          </details>
        </div>
      )}
      {status && (
        <div role="status">
          {status} <button onClick={() => note('')}>Dismiss</button>
        </div>
      )}
      {data.streaming ? (
        <div className="progress" role="status">
          Updating design · {data.step} validated changes
        </div>
      ) : (
        update && (
          <div className="notice">
            <details>
              <summary>Update {update.round} · Review feedback</summary>
              <p>{data.rounds.at(-1)?.summary}</p>
            </details>
            {update.question && !active(m).qs.some((q) => q.id === update.question) && (
              <p>Reply to {update.question} · inactive in your current choices</p>
            )}
            <div className="options">
              {view !== 'Interview' && changed.filter((k) => all[k]).map(jump)}
              {update.lost.map((x) => (
                <span key={x}>Review lost local choice · {x}</span>
              ))}
              <button onClick={dismiss}>Dismiss</button>
            </div>
          </div>
        )
      )}
      {demo && (
        <>
          <div className="scenario">
            <small>Try a brief</small>
            {['screen', 'flow', 'sdk', 'arch']
              .map((k) => [k, briefs[k]])
              .map(([k, b]) => (
                <button
                  key={k}
                  aria-pressed={s.spec === b[1] && s.question === b[2]}
                  onClick={() => setup(init[k])}
                >
                  {b[0]}
                </button>
              ))}
          </div>
          <div className="intro">
            <h1>{s.question || 'Which decision comes first?'}</h1>
            <details>
              <summary>Why this canvas?</summary>
              <p>{s.spec}</p>
              <p>
                {mode === 'ask'
                  ? 'Mixed or missing signals. Choose a direction below.'
                  : 'Matched “' +
                    home.terms.join('”, “') +
                    '”. ' +
                    (s.answer != null
                      ? 'Your follow-up picks ' + choices[s.answer] + '.'
                      : 'Your open question takes priority.') +
                    ' You can switch tools freely.'}
              </p>
            </details>
          </div>
          <div className="grill">
            <b>{question}</b>
            <Choices
              labels={choices}
              value={s.answer ?? (mode === 'ask' ? -1 : 0)}
              onChange={(answer) => change({ answer, view: null })}
            />
          </div>
        </>
      )}
      {!demo && view !== 'Interview' && view !== 'ideas' && (
        <div className="intro">
          <small>{data.label} · Simulation</small>
          <h1>{m.title}</h1>
          <p>{m.summary}</p>
          <details>
            <summary>Review the brief</summary>
            <p>{data.brief}</p>
          </details>
          <div className="options">
            {[...new Set([m.focus, 'Interview', 'Replay', 'Map', 'Work'])]
              .filter((k) => all[k])
              .map(jump)}
          </div>
        </div>
      )}
      {view === 'ask' ? (
        <p className="tray">Choose one of the directions above to open a starting view.</p>
      ) : (
        <>
          {view !== 'Interview' && view !== 'ideas' && !(mode === 'arch' && view === 'arch') && (
            <div className="strip">
              <small>
                {view === focus ? 'Suggested' : 'Exploring'} · {all[view]}
              </small>
              <div className="options">
                {view !== focus && all[focus] && (
                  <button className="link" onClick={() => go(focus)}>
                    ← Suggested
                  </button>
                )}
                {(related[view] || []).filter((k) => all[k]).map(jump)}
              </div>
            </div>
          )}
          {hasInputs && (
            <div className="shared">
              <Inputs x={x} setX={setX} />
              <button className="outcome" onClick={() => go('why')}>
                {outcomes[logic.quote(p, x)]} ↗
              </button>
            </div>
          )}
          {Object.hasOwn(tools, view) ? (
            <section className={'panel lab ' + view} id={'studio-' + view}>
              <Renderer
                library={library}
                response={'root = Studio' + view + '("' + data.key + '")'}
                isStreaming={false}
              />
            </section>
          ) : view === 'ideas' ? (
            <Ideas context={ctx} back={() => go('Interview')} streaming={data.streaming} />
          ) : view === 'modules' ? (
            <section className="panel">
              <button className="link" onClick={() => go('Interview')}>
                ← Back to decisions
              </button>
              <h2>Explore scenarios</h2>
              <p>Try a different input and compare results. Your answers stay as you left them.</p>
              <div className="scenario-list">
                {scenarios.map((e) => (
                  <article key={e.id}>
                    <h3>{e.title}</h3>
                    <p>{e.hint}</p>
                    {owners(e).map((q) => (
                      <div key={q.id}>
                        <strong>
                          {q.id} · {q.prompt}
                        </strong>
                        <p>{q.picked ? 'Your answer · ' + choice(q) : 'Suggested · ' + choice(q)}</p>
                        <button type="button" className="link" onClick={() => revisit(q.id)}>
                          Compare answers · {q.id}
                        </button>
                      </div>
                    ))}
                    <button type="button" className="primary" onClick={() => go(e.id)}>
                      Try {e.title} →
                    </button>
                  </article>
                ))}
              </div>
              <details className="more">
                <summary>Advanced · Reuse scenario definitions</summary>
                <p>
                  Download or import a reusable definition. Scenarios generated for a specific decision
                  stay with that question.
                </p>
                <label>
                  Reuse a definition <input type="file" accept=".json" onChange={reuse} />
                </label>
                {s.imported && (
                  <div className="entry">
                    <strong>
                      {m.experiments.some((e) => e.id === s.imported.id) ? 'Replace' : 'Add'} ·{' '}
                      {s.imported.title}
                    </strong>
                    <button
                      onClick={(e) => {
                        window.lavish.queuePrompt('Workshop / Reuse experiment', {
                          element: e.currentTarget,
                          queueKey: 'module',
                          data: { key: data.key, command: 'module', module: s.imported },
                        })
                        note('Definition queued for review in Conversation.')
                        change({ imported: null })
                      }}
                    >
                      Queue for review
                    </button>
                  </div>
                )}
                {scenarios
                  .filter((e) => !e.scenario)
                  .map((e) => (
                    <div className="entry" key={e.id}>
                      <div>
                        <strong>{e.title}</strong>
                        <p>
                          {data.last[e.id.toLowerCase()] || 'Starting design'} · {e.vars.length} inputs ·{' '}
                          {e.formulas.length} formulas
                        </p>
                      </div>
                      <div className="options">
                        <button onClick={() => go(e.id)}>Open</button>
                        <button onClick={() => save(e, e.id)}>Definition ↓</button>
                      </div>
                    </div>
                  ))}
              </details>
            </section>
          ) : (
            renderView(view)
          )}
          {experiment &&
            owners(experiment).map((q) => (
              <button key={q.id} className="link" onClick={() => revisit(q.id)}>
                Compare answers · {q.id}
              </button>
            ))}
          {experiment && (
            <button className="link" onClick={() => go('modules')}>
              ← Explore scenarios
            </button>
          )}
        </>
      )}
      <footer>
        <span>
          Alignment Workshop · {data.label} · Update {data.rounds.length}
        </span>
        <span>
          {local && 'Unsent edits stay in this tab. '}Sending feedback includes the current scenario.
        </span>
      </footer>
    </>
  )
  return (
    <Work.Provider value={props}>
      <Brief
        selection={selection}
        mark={mark}
        artifact={artifact}
        resume={resume}
        data={data}
        context={ctx}
        renderView={renderView}
        go={go}
        visible={writing}
        initial={initial}
      >
        {children}
      </Brief>
      {writing && status && (
        <div role="status">
          {status} <button onClick={() => note('')}>Dismiss</button>
        </div>
      )}
      <OpenProposal.Provider value={() => openBrief('review')}>{canvas}</OpenProposal.Provider>
    </Work.Provider>
  )
}
