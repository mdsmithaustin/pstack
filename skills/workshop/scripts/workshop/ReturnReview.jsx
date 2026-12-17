import React from 'react'
import { choice, ready } from './model.mjs'
import { downloadText } from './Exchange.jsx'

function outsideBrief(rounds, questions) {
  const topics = new Map()
  for (const { question, grillPrompt, finding } of rounds) {
    if (finding) topics.delete(JSON.stringify([finding.question, finding.topic]))
    if (!grillPrompt || !questions.some((q) => q.id === question)) continue
    const [header, scope] = grillPrompt.split('\n', 2)
    if (header !== 'Focused grill · ' + question || !scope?.startsWith('Scope · ')) continue
    let topic
    try {
      topic = JSON.parse(scope.slice('Scope · '.length))
    } catch {
      continue
    }
    if (typeof topic !== 'string' || !topic.trim() || topic.length > 800) continue
    const key = JSON.stringify([question, topic])
    topics.set(key, { key, question, topic })
  }
  return Array.from(topics.values())
}

export function ReturnReview({ data, blocked, steps, reviewPassage, write, trace, revisit }) {
  const qs = ready(data.base)
  const kept = qs.filter((q) => q.picked)
  const open = [
    ...qs.filter((q) => !q.picked).map((q) => q.prompt),
    ...data.focused.filter((f) => f.open || f.stale).map((f) => (f.stale ? 'Recheck · ' : '') + f.decision),
    ...data.notes
      .filter((n) => ['Objection', 'Question'].includes(n.disposition))
      .map((n) => n.disposition + ' · ' + n.text),
    ...data.context.openQuestions,
    ...data.base.unknowns,
  ]
  const discussions = outsideBrief(data.rounds, qs)
  const caller = data.context.caller
  const conflicts = data.conflicts.length > 0
  const pending = steps.length > 0
  const next = steps[0]
  const last = data.rounds.at(-1)?.timestamp
  const time = last && new Date(last).toLocaleTimeString('en-GB')
  const version = 'v' + data.n + (time ? ' · ' + time : '')
  const filename = 'brief-v' + data.n + (time ? '-' + time.replaceAll(':', '') : '') + '.md'
  const download = (
    <button disabled={blocked || conflicts} onClick={() => downloadText(filename, data.finalBrief)}>
      {pending ? 'Download saved v' + data.n + ' only' : 'Download Markdown'}
    </button>
  )
  return (
    <div className="return-review">
      <small>Saved {version} · Review only</small>
      <h3>{data.base.title}</h3>
      <div className="return-path">
        Workshop <span>→</span> Alignment <span>→</span> Poteto mode{caller && ' · ' + caller.playbook}
      </div>
      {caller && <p>{caller.item}</p>}
      {pending && (
        <div className="proposal-example return-next">
          <p role="status">
            The saved brief excludes {new Intl.ListFormat('en').format(steps.map((step) => step.item))}.
          </p>
          <button className="primary" disabled={blocked} onClick={next.run}>
            {next.label}
          </button>
        </div>
      )}
      {!pending &&
        data.conflicts.map((issue, i) => {
          const current = kept.find((q) => q.id === issue.question)
          return (
            <div key={i} className="proposal-example return-next">
              <p>
                The wording for {issue.question} assumes “{issue.basis}”.{' '}
                {current ? 'The answer is now “' + choice(current) + '”.' : 'The question changed.'}
              </p>
              <button disabled={blocked} className="primary" onClick={() => reviewPassage(issue, i)}>
                Review passage · {issue.question}
              </button>
            </div>
          )
        })}
      {!conflicts && (
        <>
          {kept.map((q) => (
            <p key={q.id}>
              <b>
                {q.id} · {q.prompt}
              </b>
              <br />
              {choice(q)}
            </p>
          ))}
          {data.focused
            .filter((f) => !f.stale && !f.open)
            .map((f) => (
              <p key={f.id}>
                <b>{f.question} · Follow-up</b>
                <br />
                {f.decision}
              </p>
            ))}
          {open.length > 0 && (
            <div className="return-open">
              <strong>Open questions and objections · {open.length}</strong>
              <ul>
                {open.slice(0, 3).map((x, i) => (
                  <li key={i}>{x}</li>
                ))}
              </ul>
              {open.length > 3 && <p>See all {open.length} in the Markdown below.</p>}
            </div>
          )}
        </>
      )}
      {discussions.length > 0 && (
        <details>
          <summary>Discussed in Grill · {discussions.length} outside this brief</summary>
          <p>Only recorded outcomes travel with the brief. Revisit a discussion to decide what to include.</p>
          {discussions.map(({ key, question, topic }) => (
            <div key={key}>
              <p>
                <b>{question}</b> · {topic}
              </p>
              <button disabled={blocked || pending || conflicts} onClick={() => revisit(question, topic)}>
                Revisit in Grill
              </button>
            </div>
          ))}
        </details>
      )}
      {!pending && !conflicts && (
        <p>Alignment checks this revision with the owner. Implementation still needs separate permission.</p>
      )}
      {data.returnReady && !pending ? (
        <>
          <p role="status">
            {data.acknowledgments?.some((a) => !a.superseded && a.role === 'caller')
              ? 'Received by ' + caller.playbook + ' through Alignment. Review only.'
              : data.acknowledgments?.some((a) => !a.superseded && a.role === 'alignment')
                ? 'Alignment reviewed this draft. Waiting for the calling playbook.'
                : 'Ready for Poteto mode. Alignment can pick up draft v' + data.n + ' from poteto.md.'}
          </p>
          {data.acknowledgments?.length > 0 && (
            <details>
              <summary>Readbacks · {data.acknowledgments.length}</summary>
              <p>Reported by the session operator. Approval is still required.</p>
              {data.acknowledgments.map((a, index) => (
                <details key={index}>
                  <summary>
                    {a.by}
                    {a.superseded ? ' · Recheck after late feedback' : a.concerns ? ' · Concerns raised' : ''}
                  </summary>
                  {a.concerns && <p>Open · {a.concerns}</p>}
                  <p>{a.readback}</p>
                </details>
              ))}
            </details>
          )}
        </>
      ) : (
        <button
          className={pending || conflicts ? '' : 'primary'}
          disabled={blocked || pending || conflicts}
          onClick={() => write('poteto')}
        >
          Return to Poteto mode
        </button>
      )}
      <div className="options">
        <button onClick={trace}>Inspect evidence</button>
        {!pending && download}
      </div>
      <details>
        <summary>
          {pending ? 'Saved Markdown' : 'Exact Markdown'} · {version}
        </summary>
        {pending && download}
        <pre>{data.finalBrief}</pre>
      </details>
    </div>
  )
}
