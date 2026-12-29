import { BRIEF_LIMIT } from './fields.mjs'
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
    if (typeof topic !== 'string' || !topic.trim() || topic.length > BRIEF_LIMIT) continue
    const key = JSON.stringify([question, topic])
    topics.set(key, { key, question, topic })
  }
  return Array.from(topics.values())
}

function ReturnStatus({ data, caller }) {
  const rows = data.acknowledgments || []
  const current = rows.filter((row) => !row.superseded)
  const received = current.some((row) => row.role === 'caller')
  const aligned = current.some((row) => row.role === 'alignment')
  const late = rows.some((row) => row.superseded)
  const concerns = current.filter((row) => row.concerns)
  const feedback = concerns.at(-1) || (late && current.findLast((row) => row.role === 'reviewer'))
  const subject = late ? 'the new feedback' : 'this brief'
  let status = 'Ready for Poteto mode. Alignment can pick up draft v' + data.n + ' from poteto.md.'
  if (received) status = caller.playbook + ' received ' + subject + ' through Alignment.'
  else if (aligned)
    status = 'Alignment reviewed ' + subject + '.' + (caller ? ' ' + caller.playbook + ' reviews next.' : '')
  else if (late)
    status =
      'New feedback needs another review by Alignment' + (caller ? ', then ' + caller.playbook : '') + '.'
  else if (feedback) status = 'Alignment reviews the feedback next.'
  const quote = feedback && (feedback.concerns || feedback.readback)
  return (
    <>
      <div className={feedback ? 'proposal-example return-next' : ''}>
        <div role="status">
          <strong>{status}</strong>
          {feedback && (
            <p>
              <bdi>{feedback.by}</bdi> ·{' '}
              {concerns.length > 1
                ? 'Latest of ' + concerns.length + ' concerns'
                : feedback.concerns
                  ? 'Concern'
                  : 'Feedback'}{' '}
              outside the brief
              <br />
              <q>
                <bdi>{quote.length > 180 ? quote.slice(0, 180) + '…' : quote}</bdi>
              </q>
            </p>
          )}
          <p>Owner approval and permission to implement are still required.</p>
        </div>
      </div>
      {rows.length > 0 && (
        <details>
          <summary>Readbacks · {rows.length}</summary>
          <p>Reported by the session operator. Readbacks confirm receipt only.</p>
          {rows.map((row, i) => (
            <div key={i}>
              <strong>
                <bdi>{row.by}</bdi>
                {row.superseded ? ' · Superseded' : ''}
              </strong>
              {row.concerns && (
                <p>
                  Concern · <bdi>{row.concerns}</bdi>
                </p>
              )}
              <p>
                <bdi>{row.readback}</bdi>
              </p>
            </div>
          ))}
        </details>
      )}
    </>
  )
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
  const discussions = outsideBrief(data.rounds, [...qs, { id: 'Brief' }, ...(data.base.sources || [])])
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
      {data.returnReady && !pending && <ReturnStatus data={data} caller={caller} />}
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
              <strong>
                {data.returnReady && !pending
                  ? 'Unresolved in the saved brief'
                  : 'Open questions and objections · ' + open.length}
              </strong>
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
      {!pending && !conflicts && !data.returnReady && (
        <p>Alignment checks this revision with the owner. Implementation still needs separate permission.</p>
      )}
      {(!data.returnReady || pending) && (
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
