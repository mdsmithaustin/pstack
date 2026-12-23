import { Interview as Decision } from './Interview.jsx'
import { Notebook } from './Ideas.jsx'
import { recover, restoreInterview } from './recovery.mjs'
import { simulate, chartExample } from './simulation.mjs'
import { Canvas } from './Canvas.jsx'
import React, { useState, useContext, useEffect, useRef } from 'react'
import { createRoot } from 'react-dom/client'
import { createLibrary, defineComponent, Renderer, useRenderNode } from '@openuidev/react-lang'
import { z } from 'zod/v4'
import {
  answerDraft,
  choice,
  clearInactivePicks,
  ready,
  probeSummary,
  replay,
  active,
  impact,
  edgeText,
  json,
  markdown,
  componentIds,
  diagram,
} from './model.mjs'
import { LiveMap } from './LiveMap.jsx'
import { Experiment } from './Experiment.jsx'
import { reconcile } from './rebase.mjs'
import { flushSync } from 'react-dom'
let d = JSON.parse(document.querySelector('#payload').textContent),
  saved = d.draft || d.base
const tab = crypto.randomUUID()
const View = React.memo(Renderer)
const C = React.createContext(null)
const use = () => useContext(C)
const drawing = document.getElementById('drawing')
const titles = {
  Interview: 'Decisions',
  Replay: 'Replay saved scenario',
  Records: 'Record & messages',
  Map: 'State diagram',
  Work: 'Handoff',
  Permissions: 'Who can act?',
}
const unique = (xs) => [...new Set(xs)]
function Interview() {
  return <Decision context={use()} streaming={d.streaming} />
}
function Replay() {
  const { m, rows, example, choose, delta, local } = use()
  return (
    <>
      <p>Trace the steps using the current rules. To answer a question, return to Decisions.</p>
      <label className="line">
        Example
        <select value={example} onChange={(e) => choose(+e.target.value)}>
          {m.cases.map((c, i) => (
            <option value={i} key={i}>
              {c.title}
              {delta.changed.includes(c.title) ? ' · changed' : ''}
            </option>
          ))}
        </select>
      </label>
      {m.cases[example].probe && <p className="probe">{probeSummary(m, m.cases[example])}</p>}
      <div className="path">
        {[m.start, ...rows.filter((r) => r.allowed).map((r) => r.to)].map((v, i) => (
          <React.Fragment key={i}>
            {i > 0 && <b>→</b>}
            <span>{v}</span>
          </React.Fragment>
        ))}
      </div>
      <ol className="steps">
        {rows.map((r, i) => (
          <li key={i} className={r.allowed ? 'ok' : 'no'} id={'case-' + example + '-step-' + i}>
            <div>
              <small>{r.actor}</small>
              <strong>{r.action}</strong>
            </div>
            <div>
              <small>
                {r.unresolved
                  ? 'Unresolved'
                  : r.allowed
                    ? 'v' + r.version + ' · ' + r.to
                    : 'Blocked · ' + r.from}
              </small>
              {r.unresolved ? 'Waiting for a rule' : r.allowed ? r.event : 'No write or event'}
            </div>
            <div className="refs">
              {r.when
                .split('&')
                .filter(Boolean)
                .map((v) => (
                  <a key={v} href={'#' + v.split('=')[0]}>
                    {v.split('=')[0]}
                  </a>
                ))}
            </div>
          </li>
        ))}
      </ol>
      <p className="hint">
        Predicted from {local ? 'your local answers' : d.label.toLowerCase()}. Simulation only.
      </p>
    </>
  )
}
function Records() {
  const { rows, m, example } = use()
  return (
    <>
      <p>{m.cases[example].title}</p>
      <div className="table">
        <table>
          <thead>
            <tr>
              <th>Command</th>
              <th>State after</th>
              <th>Event</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                <td>{r.action}</td>
                <td>
                  v{r.version} · {r.to}
                </td>
                <td>{r.event || 'None'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}
function Permissions() {
  const { m } = use(),
    { edges } = active(m),
    actors = unique([...m.edges, ...m.cases.flatMap((c) => c.steps)].map((e) => e.actor))
  return (
    <div className="table">
      <table>
        <thead>
          <tr>
            <th>State</th>
            {actors.map((a) => (
              <th key={a}>{a}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {unique([m.start, ...edges.map((e) => e.to)]).map((s) => (
            <tr key={s}>
              <th>{s}</th>
              {actors.map((a) => (
                <td key={a}>
                  {edges
                    .filter((e) => e.from === s && e.actor === a)
                    .map((e) => e.action)
                    .join(', ') || '—'}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
function MapView() {
  return <LiveMap context={use()} board={drawing} source={diagram(saved)} streaming={d.streaming} />
}
function Work() {
  const { m } = use()
  return (
    <>
      <h3>Proposed work</h3>
      <ul>
        {active(m).tasks.map((t, i) => (
          <li key={i}>
            {t.text} <i>{t.when}</i>
          </li>
        ))}
      </ul>
      <Notebook m={m} />
      <h3>Still to verify</h3>
      <ul>
        {m.unknowns.map((s, i) => (
          <li key={i}>{s}</li>
        ))}
      </ul>
    </>
  )
}
const views = { Interview, Replay, Map: MapView, Permissions, Work, Records }
function allViews() {
  return componentIds(saved)
}
function title(name) {
  return titles[name] || saved.experiments.find((e) => e.id === name).title
}
const cache = new Map()
function section(name) {
  if (cache.has(name)) return cache.get(name)
  const Body = views[name]
  const component = defineComponent({
    name,
    props: z.object({ version: z.string() }),
    component: ({ props }) => {
      const context = use()
      const exp = context.m.experiments?.find((e) => e.id === name)
      if (!Body && !exp) return null
      return (
        <section
          id={name}
          className={'panel ' + (Body ? name : 'custom')}
          data-version={props.version}
          data-lavish-revision={d.last[name.toLowerCase()]}
        >
          {name !== 'Interview' && (
            <h2>
              <span>{Body ? String(saved.views.indexOf(name) + 1).padStart(2, '0') : 'What if'}</span>
              {title(name)}
            </h2>
          )}
          {Body ? <Body /> : <Experiment experiment={exp} context={context} />}
        </section>
      )
    },
  })
  cache.set(name, component)
  return component
}
function libraryFor(names) {
  const sections = names.map(section)
  const Board = defineComponent({
    name: 'Board',
    props: z.object({ children: z.array(z.union(sections.map((s) => s.ref))) }),
    component: ({ props }) => {
      const render = useRenderNode()
      return (
        <div className="board">
          {props.children.map((node, i) => (
            <React.Fragment key={i}>{render(node)}</React.Fragment>
          ))}
        </div>
      )
    },
  })
  return createLibrary({ root: 'Board', components: [Board, ...sections] })
}
function Changes() {
  const { delta, m } = use()
  return (
    <details className="changes">
      <summary>
        Compare with draft v{d.n}
        {delta.changed.length > 0 &&
          ' · ' + delta.changed.length + (delta.changed.length === 1 ? ' changed example' : ' changed examples')}
      </summary>
      {['title', 'summary', 'start', 'delivery', 'architecture', 'guarantee', 'focus']
        .filter((k) => json(m[k]) !== json(d.base[k]))
        .map((k) => (
          <p key={k}>Changed · {k}</p>
        ))}
      {(m.experiments || []).map((e) => {
        const prev = d.base.experiments?.find((p) => p.id === e.id)
        return (
          json(e) !== json(prev) && (
            <p key={e.id}>
              {prev ? 'Updated' : 'New'} experiment · {e.title}
            </p>
          )
        )
      })}
      {(d.base.experiments || [])
        .filter((e) => !m.experiments?.some((n) => n.id === e.id))
        .map((e) => (
          <p key={e.id}>Removed experiment · {e.title}</p>
        ))}
      <Notebook m={m} />
      {m.questions.map((q) => {
        const prev = d.base.questions.find((p) => p.id === q.id)
        return (
          json(q) !== json(prev) && (
            <p key={q.id}>
              {q.id} · {q.prompt} {prev ? choice(prev) + ' → ' : ''}
              {choice(q)}
            </p>
          )
        )
      })}
      {Object.entries({
        changed: 'Changed or new',
        removed: 'Removed examples',
        added: 'New rules',
        lost: 'Removed rules',
        work: 'Added work',
        dropped: 'Removed work',
        activated: 'Now relevant',
        deactivated: 'No longer applies',
        newQuestions: 'New open questions',
        oldQuestions: 'Removed open questions',
      }).map(
        ([k, v]) =>
          delta[k].length > 0 && (
            <div key={k}>
              <h3>{v}</h3>
              <ul>
                {delta[k].map((x, i) => (
                  <li key={i}>{typeof x === 'string' ? x : x.text || edgeText(x)}</li>
                ))}
              </ul>
            </div>
          ),
      )}
      <p>
        Unchanged examples ·{' '}
        {m.cases
          .filter((c) => !delta.changed.includes(c.title))
          .map((c) => c.title)
          .join(', ') || 'None'}
      </p>
    </details>
  )
}
function App({ resume }) {
  const interview = resume?.interview
  const [m, set] = useState(() => restoreInterview(saved, interview, d.key)),
    [notice, note] = useState(interview && interview.key !== d.key
      ? 'The brief changed. Check these unsent answers before re-entering them: ' +
        interview.edits.map((e) => e.id + ' · ' + (e.other ?? e.label)).join(' / ')
      : '')
  const [questionId, focusQuestion] = useState(interview?.key === d.key ? interview.decision : null)
  const [trials, setTrials] = useState({})
  function tryExample(scene, patch, action) {
    const key = json(scene)
    setTrials(all => {
      const prior = all[scene.id]
      const trial = simulate(prior?.key === key ? prior : {}, patch, action)
      return { ...all, [scene.id]: { ...trial, key } }
    })
  }
  const [textMode, setTextMode] = useState(interview?.textMode ?? false)
  const qs = React.useMemo(() => ready(m), [m])
  const decision = (qs.find((q) => q.id === questionId) || qs.find((q) => !q.picked) || qs[0])?.id
  const [widgets, setWidgets] = useState({}),
    [update, announce] = useState(null)
  const library = React.useMemo(() => libraryFor(allViews()), [json(allViews())])

  const local = React.useMemo(() => m !== saved && json(m) !== json(saved), [m, saved])
  const delta = React.useMemo(() => impact(d.base, m), [d.base, m])
  const [example, choose] = useState(() =>
    Math.max(
      0,
      m.cases.findIndex(
        (c) =>
          delta.changed.includes(c.title) ||
          (!delta.changed.length && replay(m, c.steps).some((e) => e.when)),
      ),
    ),
  )
  const rows = React.useMemo(() => replay(m, m.cases[example]?.steps ?? []), [m, example])
  useEffect(() => {
    function receive(ev) {
      if (ev.source !== window.parent || ev.origin !== location.origin || ev.data?.type !== 'workshop-update')
        return
      const next = ev.data.snapshot
      if (!next || next.sequence < d.sequence) return
      if (next.sequence === d.sequence) {
        const restored = next.restoredRevision
        if (!restored || !d.workspace || next.workspace !== d.workspace || next.key === d.key ||
            restored.from !== d.key || restored.to !== next.key || restored.sequence !== d.sequence) return
        document.querySelector('#payload').textContent = json(next)
      }
      const result = reconcile({ saved, m, widgets, example }, next)
      const savedDetails = [...document.querySelectorAll('details')].map((el) => [
        el.closest('[id]').id,
        el.querySelector('summary')?.textContent,
        el.open,
      ])
      const anchor =
        window.scrollY > 55 &&
        [...document.querySelectorAll('section')].find((el) => el.getBoundingClientRect().bottom > 18)
      const top = anchor && anchor.getBoundingClientRect().top
      const focus = document.activeElement
      const active = focus?.closest('section')
      const idx = active
        ? [...active.querySelectorAll('input,select,button,summary,[tabindex]')].indexOf(focus)
        : -1
      const arrived =
        next.followUp?.kind === 'ask' &&
        next.key !== d.key &&
        next.rounds.at(-1)?.followUp?.kind === 'ask'
      const feedback = next.rounds.length > d.rounds.length
      const textPicks = feedback && next.rounds.at(-1)?.textPicks
      const incoming = next.draft || next.base
      if (textPicks)
        result.model.questions = result.model.questions.map((q, i) =>
          textPicks.includes(q.id) ? incoming.questions[i] : q,
        )
      const advance = arrived && json(result.model) === json(incoming)
      d = next
      saved = d.draft || d.base
      document.querySelector('[data-lavish-revisions]').textContent = json(d.rounds.slice(-6))
      flushSync(() => {
        if (advance) focusQuestion(next.followUp.question)
        else if (textPicks) focusQuestion(decision)
        const display = feedback && next.rounds.at(-1)?.display
        if (display && display.tab === tab && decision === display.id) {
          const chart = next.rounds.findLast(r => r.chart && r.revision === next.key && r.question === decision)
          const scene = next.illustrations[decision] ?? (chart && chartExample(decision, chart.chart))
          if (scene?.kind) {
            tryExample(scene, { view: display.view })
            setTextMode(false)
          }
        }
        set(result.model)
        setWidgets(result.widgets)
        choose(result.example)
        if (feedback || result.lost.length) {
          note('')
          announce({ round: d.rounds.length, question: d.rounds.at(-1)?.question, lost: result.lost })
        }
      })
      for (const el of document.querySelectorAll('details')) {
        const prior = savedDetails.find(
          ([id, title]) => id === el.closest('[id]').id && title === el.querySelector('summary')?.textContent,
        )
        if (prior) el.open = prior[2]
      }
      if (idx >= 0 && !focus.isConnected)
        document
          .getElementById(active.id)
          ?.querySelectorAll('input,select,button,summary,[tabindex]')
          [idx]?.focus({ preventScroll: true })
      if (advance && document.querySelector('.interview')) window.scrollTo(0, 0)
      else if (anchor) {
        const target = document.getElementById(anchor.id)
        if (target) window.scrollBy(0, target.getBoundingClientRect().top - top)
      }
      window.dispatchEvent(new Event('workshop-updated'))
    }
    window.addEventListener('message', receive)
    return () => window.removeEventListener('message', receive)
  }, [m, widgets, example, decision])
  function select(id, i, other) {
    focusQuestion(id)
    const next = {
      ...m,
      questions: m.questions.map((q) => {
        if (q.id !== id) return { ...q }
        const picked = i !== -1 || !!other?.trim()
        if (!picked && q.recommendation)
          return { ...q, answer: q.options.indexOf(q.recommendation), other: undefined, picked: false }
        return { ...q, answer: i, other, picked }
      }),
    }
    clearInactivePicks(next)
    const diff = impact(m, next).changed
    if (
      !m.questions.find((q) => q.id === id)?.compare &&
      diff.length &&
      !diff.includes(m.cases[example].title)
    )
      choose(m.cases.findIndex((c) => diff.includes(c.title)))
    set(next)
  }
  function queue(e, command, pin, sendNow = false, reason) {
    if (!window.lavish?.queuePrompt) return note('Open the live PStack Workshop to submit feedback.')
    const message =
      command === 'resume'
        ? 'Continue review'
        : command === 'figma'
          ? 'Check Figma'
          : command === 'answers'
            ? active(m)
                .qs.filter((q) => q.picked)
                .map((q) => q.id + ' · ' + (q.other ? 'Other' : choice(q)))
                .join(' / ')
            : command === 'keep'
              ? 'Keep as next draft'
              : 'Discard proposal'
    window.lavish.queuePrompt(
      'Workshop / ' +
        message +
        (pin ? ' · Save ' + pin.question + (pin.boundary ? ' boundary' : ' example') : ''),
      {
        element: e.currentTarget,
        sendNow,
        queueKey: 'workshop-decision',
        data: {
          key: d.key,
          command,
          ...(sendNow && command === 'answers' ? { review: true, reason } : {}),
          pin,
          ...answerDraft(m),
        },
      },
    )
    note(
      command === 'figma'
        ? 'Checking linked frames in Figma…'
        : sendNow && command !== 'answers'
          ? 'Sending review…'
          : sendNow
            ? 'Sending your answers. Check Conversation for the receipt.'
            : 'Queued in Conversation. Click Send to Agent to submit.',
    )
  }
  function download() {
    const text = markdown(
      m,
      local ? 'Local preview' : d.label,
      d.brief,
      d.log,
      d.context,
      local ? undefined : d.followUp,
      d.polls,
    )
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([text], { type: 'text/markdown' }))
    a.download = 'alignment-' + (local ? 'preview' : d.draft ? 'proposal' : 'draft') + '-v' + d.n + '.md'
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 4000)
  }
  return (
    <C.Provider
      value={{
        m,
        saved,
        set,
        revision: d.key,
        startingPoints: d.context?.startingPoints,
        illustrations: d.illustrations,
        tab, trials, tryExample,
        chart: d.rounds.findLast(r => r.chart && r.revision === d.key && r.question === decision),
        hasProposal: !!d.draft,
        round: d.rounds.length,
        figma: d.figma,
        reviewers: d.reviewers,
        polls: d.polls || [],
        pollMessage: d.log.at(-1)?.verdict === 'Deferred' ? d.log.at(-1).reason : '',
        followUp: d.followUp,
        grill: d.grill,
        earlierGroups: d.rounds.flatMap((r) => (r.followUp?.questions ? [r.followUp.questions] : [])),
        textMode,
        setTextMode,
        decision,
        questionId,
        focusQuestion,
        rows,
        example,
        choose,
        select,
        local,
        queue,
        delta,
        widgets,
        setWidgets,
        note,
        reset: () => {
          focusQuestion(null)
          set(saved)
          note('')
        },
      }}
    >
      <main id="studio">
        <Canvas
          resume={resume}
          context={C}
          data={d}
          download={download}
          labels={Object.fromEntries(allViews().map((id) => [id, title(id)]))}
          status={notice}
          update={update}
          dismiss={() => announce(null)}
          renderView={(id) => (
            <View
              key={id}
              library={library}
              response={
                'root = Board([' +
                id.toLowerCase() +
                '])\n' +
                id.toLowerCase() +
                ' = ' +
                id +
                '("' +
                (d.last[id.toLowerCase()] || 'seed') +
                '")'
              }
              isStreaming={false}
            />
          )}
        >
          <Changes />
        </Canvas>
      </main>
    </C.Provider>
  )
}
recover(d.workspace).then((resume) => {
  createRoot(document.getElementById('app')).render(<App resume={resume} />)
})
