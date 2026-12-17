import { choice } from './model.mjs'
import React, { useState, useEffect, useRef } from 'react'

function send(request, id) {
  parent.postMessage(
    {
      type: 'workshop-figma',
      id,
      request,
      artifact_load_token: new URLSearchParams(location.search).get('artifact_load_token'),
    },
    '*',
  )
}

function changedParagraphs(base, other) {
  const a = base.split('\n\n'),
    b = other.split('\n\n')
  let head = 0,
    tail = 0
  while (head < Math.min(a.length, b.length) && a[head] === b[head]) head++
  while (tail < Math.min(a.length, b.length) - head && a.at(-tail - 1) === b.at(-tail - 1)) tail++
  return [a.slice(head, a.length - tail).join('\n\n'), b.slice(head, b.length - tail).join('\n\n')]
}
function SpecReturn({
  link,
  brief,
  locked,
  stage,
  ask,
  agent,
  grill,
  findings,
  reading,
  bookmark,
  question,
}) {
  const same = reading?.token === link.token && reading?.before === brief && reading?.id === question.id
  const merge = same ? reading.merge : null
  const part = same ? reading.part : null
  const mark = (patch) =>
    bookmark({ token: link.token, before: brief, id: question.id, part, merge, ...patch })
  const edit = (merge) => mark({ merge })
  const select = (part) => mark({ part })
  const remote = link.remote.body
  const local = brief.trimEnd()
  const shared = link.base?.body
  if (remote === local) return <p>Working brief and Spec match. Decisions stay in Workshop.</p>
  if (remote === shared && link.sent != null)
    return <p>The saved Spec has no new wording. Review local changes before sending.</p>
  const [before, after] = changedParagraphs(local, remote)
  const conflict = shared != null && link.sent?.trimEnd() !== local
  const protectedText = /\[\/?comment:|!\[|<embed|<figma/i.test(remote)
  const sentences =
    after.length <= 1200 && !after.includes('\n') && typeof Intl.Segmenter === 'function'
      ? Array.from(
          new Intl.Segmenter(undefined, { granularity: 'sentence' }).segment(after),
          (s) => s.segment,
        )
      : []
  const topic = part == null ? after || before : sentences[part].trim()
  const related = findings.filter((f) => f.origin === link.url)
  const body = merge ?? remote
  return (
    <>
      {conflict && <p role="alert">Both versions changed. Review the last shared text before choosing.</p>}
      <div className="passages">
        <section>
          <small>In the brief</small>
          <p>{before || 'No prior wording'}</p>
        </section>
        <section className="incoming">
          <small>Proposed in Figma</small>
          <p>
            {sentences.length > 1
              ? sentences.map((sentence, i) => (
                  <React.Fragment key={i}>
                    <button
                      className="clause"
                      aria-pressed={part === i}
                      onClick={() => select(part === i ? null : i)}
                    >
                      {sentence.trimEnd()}
                    </button>
                    {sentence.slice(sentence.trimEnd().length)}
                  </React.Fragment>
                ))
              : after || 'Passage removed'}
          </p>
        </section>
      </div>
      {sentences.length > 1 && (
        <p className="clause-hint">
          {part == null
            ? 'Select a sentence to grill just that part.'
            : 'Grill focuses on the highlighted sentence. Review still includes the full change.'}
        </p>
      )}
      {agent && (
        <div className="word-change">
          <small>Pending agent suggestion · {agent.question}</small>
          <ins>{agent.after}</ins>
          <p>{agent.reason}</p>
        </div>
      )}
      {related.map((f) => (
        <button key={f.id} className="linked-result" onClick={() => grill(f.topic, f.origin, f)}>
          <b>
            {f.stale ? 'Recheck' : f.open ? 'Still open' : 'In brief'} · {f.question}
          </b>{' '}
          {f.decision} ↗
        </button>
      ))}
      {protectedText && <p>Reconcile plain wording here. Keep anchors and embedded content in Figma.</p>}
      {merge != null && (
        <label>
          Wording to bring into the brief
          <textarea
            rows="7"
            aria-label="Reconciled Spec"
            value={merge}
            onChange={(e) => edit(e.target.value)}
            maxLength={12000}
          />
        </label>
      )}
      <div className="options exchange-actions">
        <button
          className="primary"
          disabled={
            locked ||
            !body.trim() ||
            body.length > 12000 ||
            body === brief ||
            (protectedText && merge == null)
          }
          onClick={() => stage(body, link.token)}
        >
          {merge != null ? 'Review my edit →' : 'Review in brief →'}
        </button>
        {merge == null ? (
          <>
            <button disabled={locked} onClick={() => grill(topic, link.url)}>
              {part == null ? 'Grill this change' : 'Grill sentence'}
            </button>
            <button className="quiet" onClick={() => edit(protectedText ? brief : remote)}>
              Edit wording
            </button>
            <button
              className="quiet"
              disabled={locked || topic.length > 3000}
              onClick={() => ask(after ? topic : 'Removed in Figma: ' + before)}
            >
              Ask agent
            </button>
          </>
        ) : (
          <button onClick={() => edit(null)}>Cancel edit</button>
        )}
      </div>
      <details>
        <summary>Read the full comparison</summary>
        {shared != null && (
          <>
            <small>Last shared wording</small>
            <pre>{shared}</pre>
          </>
        )}
        <small>Current working brief</small>
        <pre>{brief}</pre>
        <small>Figma Spec</small>
        <pre>{remote}</pre>
      </details>
    </>
  )
}

function JamReturn({
  link,
  notes,
  question,
  add,
  ask,
  locked,
  grill,
  selected,
  selectCard,
  savedNotes,
  undo,
  findings,
}) {
  const base = link.base?.cards || []
  const rows = link.remote.cards
  const missing = base.filter((a) => !rows.some((b) => a.id === b.id))
  const cards = rows
    .filter((c) => c.text.trim())
    .map((c) => {
      const origin = link.url.split('?')[0] + '?node-id=' + c.id.replace(':', '-')
      const kept = notes.find((n) => n.question === question.id && n.text === c.text.trim())
      const previous = base.find((b) => b.id === c.id && b.text !== c.text)
      const sent = !previous && link.pairs?.some((p) => p.id === c.id)
      const finding = findings.findLast((f) => f.origin === origin && f.topic === c.text.trim())
      const staged = kept && !savedNotes.some((n) => n.id === kept.id)
      const status = kept
        ? kept.disposition + (staged ? ' · unsaved' : ' · saved')
        : sent
          ? 'Shared from brief'
          : finding
            ? finding.stale
              ? 'Recheck'
              : finding.open
                ? 'Open question'
                : 'Decision recorded'
            : null
      return { ...c, origin, previous, kept, staged, status, finding }
    })
  const pending = cards.filter((c) => !c.status || c.finding?.stale)
  const current = cards.find((c) => c.origin === selected) || pending[0] || cards[0]
  const [deferred, defer] = useState([])
  const next = pending.find((c) => c !== current && !deferred.includes(c.id))
  return (
    <>
      <div className="board-count">
        {pending.length} to review · {cards.length} on FigJam
        {missing.length > 0 && ' · ' + missing.length + ' missing since last share'}
      </div>
      {missing.map((c) => (
        <blockquote key={c.id}>
          Missing from section · {c.text} <br />
          Local notes are preserved.
        </blockquote>
      ))}
      {!current && <p>No notes in this section yet.</p>}
      <div className="jam-list">
        {cards.map((c) => {
          const picked = c === current
          const full = notes.length >= 120 || c.text.trim().length > 800
          const keep = (disposition) => {
            add({ text: c.text.trim(), origin: c.origin, question: question.id, disposition })
            selectCard(c.origin)
          }
          return (
            <article key={c.id} className={picked ? 'active' : ''}>
              <button className="jam-select" aria-expanded={picked} onClick={() => selectCard(c.origin)}>
                <i aria-hidden="true" />
                <span>{c.text}</span>
                <em>{c.status || (c.previous ? 'Changed' : 'Review')}</em>
              </button>
              {picked && (
                <div className="jam-detail">
                  {c.previous && <del>{c.previous.text}</del>}
                  {c.finding && (
                    <p>
                      {c.finding.stale ? 'Needs review' : c.finding.open ? 'Open' : 'Recorded'} ·{' '}
                      {c.finding.decision}
                    </p>
                  )}
                  {c.staged && (
                    <p>
                      {c.kept.disposition === 'Objection'
                        ? 'This stays open in the final brief.'
                        : 'This goes on the idea board.'}{' '}
                      Save the draft to keep it.
                    </p>
                  )}
                  <div className="options">
                    {!c.kept && (
                      <>
                        <button disabled={full} onClick={() => keep('Idea')}>
                          Keep as idea
                        </button>
                        <button disabled={full} onClick={() => keep('Objection')}>
                          Keep as objection
                        </button>
                      </>
                    )}
                    {c.staged && <button onClick={() => undo(c.kept.id)}>Undo</button>}
                    <button
                      disabled={locked}
                      onClick={() => {
                        selectCard(c.origin)
                        grill(c.text.trim(), c.origin, c.finding)
                      }}
                    >
                      {c.finding ? 'Revisit' : 'Grill this'}
                    </button>
                    {!c.kept && (
                      <button
                        className="quiet"
                        disabled={locked || c.text.length > 3000}
                        onClick={() => ask(c.text)}
                      >
                        Ask agent
                      </button>
                    )}
                    {next && (
                      <button
                        className="quiet"
                        onClick={() => {
                          defer([...deferred, c.id])
                          selectCard(next.origin)
                        }}
                      >
                        Next note →
                      </button>
                    )}
                    <a href={c.origin} target="_blank" rel="noreferrer">
                      Source ↗
                    </a>
                  </div>
                </div>
              )}
            </article>
          )
        })}
      </div>
    </>
  )
}

export function NativeExchange(props) {
  const { kind, select, question: q, data, compare, status, local, dirty } = props
  const open = props.notes.filter(
    (n) => n.question === q.id && ['Question', 'Objection'].includes(n.disposition),
  )
  return (
    <div className="native">
      <section className="decision-context">
        <div className="scope-row">
          <small>
            {q.id} · Draft v{data.n} · {status}
          </small>
          <button className="quiet" onClick={compare}>
            {local ? 'Finish in Grill →' : 'Test outcomes →'}
          </button>
        </div>
        <h3>{q.prompt}</h3>
        {q.picked ? (
          <p className="working-answer">{choice(q)}</p>
        ) : (
          data.base.summary && <p className="exchange-goal">{data.base.summary}</p>
        )}
        <details>
          <summary>
            Decision context
            {open.length > 0 && ' · ' + open.length + ' open team ' + (open.length === 1 ? 'note' : 'notes')}
          </summary>
          {q.situation && <p>{q.situation}</p>}
          {open.map((n) => (
            <blockquote key={n.id}>{n.text}</blockquote>
          ))}
          {open.length > 0 && <button onClick={props.objections}>Review notes</button>}
        </details>
        {local && <p>Review and send your answers in Grill before bringing changes into the brief.</p>}
        {dirty && <p>Save the draft before asking the agent or sharing changes.</p>}
      </section>
      <div className="options native-tabs">
        <button
          aria-label="Figma Spec · Review wording"
          aria-pressed={kind === 'spec'}
          onClick={() => select('spec')}
        >
          Figma Spec<span> · Review wording</span>
        </button>
        <button
          aria-label="FigJam · Gather ideas"
          aria-pressed={kind === 'jam'}
          onClick={() => select('jam')}
        >
          FigJam<span> · Gather ideas</span>
        </button>
      </div>
      <Target key={kind + props.question.id} kind={kind} {...props} />
    </div>
  )
}
function Target({
  kind,
  data,
  question,
  brief,
  notes,
  locked,
  stage,
  add,
  ask,
  review,
  grill,
  selected,
  selectCard,
  undo,
  reading,
  bookmark,
}) {
  const findings = (data.focused || []).filter((f) => f.question === question.id)
  const spec = kind === 'spec'
  const [unlink, confirmUnlink] = useState(false)
  const [link, setLink] = useState(null),
    [url, setURL] = useState(''),
    [preview, show] = useState(null),
    [busy, wait] = useState('status'),
    [error, fail] = useState(''),
    [notice, say] = useState(''),
    [away, visit] = useState(false)
  const pending = useRef(),
    latest = useRef()
  function request(action) {
    if (pending.current) return
    fail('')
    say('')
    wait(action)
    const id = crypto.randomUUID()
    const timeout = setTimeout(() => {
      pending.current = null
      wait('')
      show(null)
      fail('No receipt. Check Figma before another write.')
    }, 195000)
    pending.current = { id, action, timeout }
    send(
      {
        action,
        kind,
        url: url.trim(),
        question: question.id,
        key: data.key,
        token: action === 'write' ? preview?.id : link?.token,
      },
      id,
    )
  }
  latest.current = request
  useEffect(() => {
    function receive(e) {
      const p = pending.current
      if (
        !p ||
        e.source !== parent ||
        e.origin !== location.origin ||
        e.data?.type !== 'workshop-figma-receipt' ||
        e.data.id !== p.id
      )
        return
      clearTimeout(p.timeout)
      pending.current = null
      wait('')
      const r = e.data.result
      show(r.preview || null)
      if (r.error) {
        fail(r.error)
        if (p.action === 'write') {
          latest.current('status')
          fail(r.error)
        }
        return
      }
      setLink(r.link)
      if (r.drift) say('Figma changed during review. Check the new return before publishing.')
      if (p.action === 'write') say('Published and checked against Figma.')
      if (p.action === 'pull') say('Checked just now. Your answers are unchanged.')
      if (p.action === 'unlink') {
        confirmUnlink(false)
        setURL('')
        say('Disconnected. The file is unchanged.')
      }
    }
    window.addEventListener('message', receive)
    latest.current('status')
    return () => {
      window.removeEventListener('message', receive)
      clearTimeout(pending.current?.timeout)
      pending.current = null
    }
  }, [])
  useEffect(() => {
    show(null)
  }, [data.key, locked])
  useEffect(() => {
    if (!away) return
    function returned() {
      if (document.visibilityState !== 'visible') return
      visit(false)
      latest.current('pull')
    }
    document.addEventListener('visibilitychange', returned)
    window.addEventListener('focus', returned)
    return () => {
      document.removeEventListener('visibilitychange', returned)
      window.removeEventListener('focus', returned)
    }
  }, [away])
  const priorAgent = useRef(data.briefEdit)
  useEffect(() => {
    if (data.briefEdit && !priorAgent.current && link?.remote && !preview && !busy) latest.current('pull')
    priorAgent.current = data.briefEdit
  }, [data.briefEdit])
  const remote = link?.remote
  const name = spec ? 'Spec' : 'section'
  const available = spec
    ? remote?.body !== brief.trimEnd()
    : notes.some(
        (n) =>
          n.question === question.id &&
          n.disposition !== 'Addressed' &&
          !link?.sent?.includes(n.id) &&
          !remote?.cards.some((c) => c.text === n.text) &&
          !(link && n.origin?.split('?')[0] === link.url.split('?')[0]),
      )
  const picks = data.base.questions.filter((q) => q.picked).map((q) => q.id)
  const writeLabel = spec ? 'Preview sending brief to Figma' : 'Preview sending notes to FigJam'
  return (
    <>
      {!link && (
        <p>
          {spec
            ? 'Share the saved brief for a wording review. Decisions and conversation stay here.'
            : 'Give the team the question and its stakes. New notes come back for review.'}
        </p>
      )}
      {link ? (
        <div className="native-link">
          <a
            href={link.url}
            target="_blank"
            rel="noreferrer"
            onClick={() => {
              visit(true)
              show(null)
            }}
          >
            {spec ? 'Open in Figma' : 'Open FigJam'} ↗
          </a>
          <button
            disabled={!!busy}
            onClick={() => {
              visit(false)
              request('pull')
            }}
          >
            Check for changes
          </button>
        </div>
      ) : (
        busy !== 'status' && (
          <>
            <label>
              {spec ? 'Spec, Design or FigJam link' : 'FigJam board or section link'}
              <input
                type="url"
                placeholder="https://www.figma.com/…"
                value={url}
                onChange={(e) => {
                  setURL(e.target.value)
                  show(null)
                }}
                disabled={!!busy}
              />
            </label>
            <p>
              Paste a node link to read it, or a file link without a selection to create a new {name} on the
              canvas.
            </p>
            <div className="options">
              <button disabled={!!busy || !url.trim()} onClick={() => request('pull')}>
                Read existing {name}
              </button>
              <button disabled={!!busy || locked || !url.trim()} onClick={() => request('preview')}>
                Preview new {name}
              </button>
            </div>
          </>
        )
      )}
      {link?.uncertain && !error && <p role="alert">Check Figma to verify the last write.</p>}
      {away && (
        <p>Return to this tab to check for changes, or check manually if Figma opened in another window.</p>
      )}
      {busy && (
        <p role="status">
          {busy === 'write' ? 'Writing and verifying…' : busy === 'pull' ? 'Checking Figma…' : 'Preparing…'}
        </p>
      )}
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}

      {data.draft && !data.streaming && <button onClick={review}>Review agent proposal →</button>}
      {spec && remote && remote.body !== brief.trimEnd() && picks.length > 0 && (
        <p>Saving changed wording will reopen {picks.join(', ')}. Prior answers stay in Decision history.</p>
      )}
      {remote && !preview && (
        <div className="native-review">
          {spec ? (
            <SpecReturn
              agent={data.briefEdit}
              key={link.token}
              {...{ link, brief, locked, stage, ask, grill, findings, reading, bookmark, question }}
            />
          ) : (
            <JamReturn
              {...{
                link,
                notes,
                question,
                add,
                ask,
                locked,
                grill,
                selected,
                selectCard,
                undo,
                findings,
                savedNotes: data.notes,
              }}
            />
          )}
        </div>
      )}
      {preview && !locked && (
        <div className="native-review">
          <small>
            Outbound · v{preview.version} · {preview.create ? 'New ' + name : 'Update ' + name}
          </small>
          <p>{preview.url}</p>
          {spec ? (
            preview.create ? (
              <pre>{preview.body.content}</pre>
            ) : (
              <div className="word-change">
                <del>{preview.body.change.oldText}</del>
                <ins>{preview.body.change.newText}</ins>
              </div>
            )
          ) : (
            <>
              <h3>{preview.body.title}</h3>
              {preview.create && (
                <>
                  <p>{preview.body.intro}</p>
                  <p>{preview.body.invitation}</p>
                </>
              )}
              {preview.body.items.map((n) => (
                <p key={n.id}>
                  {n.disposition} · {n.text}
                </p>
              ))}
            </>
          )}
          <div className="options">
            <button className="primary" disabled={!!busy} onClick={() => request('write')}>
              Publish to Figma
            </button>
            <button disabled={!!busy} onClick={() => show(null)}>
              Cancel
            </button>
          </div>
        </div>
      )}
      {link && !preview && (
        <div className="options native-footer">
          {remote && (
            <span>
              {remote.header?.trim().replace(/^# /, '') || 'Section ' + remote.id}
              {link.version && ' · Shared v' + link.version} · Checked{' '}
              {new Date(link.checked).toLocaleTimeString()}
            </span>
          )}
          {remote && available && (
            <button
              disabled={!!busy || locked || link.uncertain || (spec && data.conflicts.length > 0)}
              onClick={() => request('preview')}
            >
              {writeLabel}
            </button>
          )}
          <details className="connection">
            <summary>Connection</summary>
            {unlink ? (
              <>
                <p>Forget the saved comparison and link? Workshop and Figma content will remain.</p>
                <button disabled={!!busy} onClick={() => request('unlink')}>
                  Forget link
                </button>
                <button onClick={() => confirmUnlink(false)}>Stay linked</button>
              </>
            ) : (
              <button disabled={!!busy} onClick={() => confirmUnlink(true)}>
                Disconnect locally
              </button>
            )}
          </details>
        </div>
      )}
    </>
  )
}
