import { defaultMarkdownParser as parser } from 'prosemirror-markdown'
import { sections, locate, spliceSection } from './sections.mjs'
import { downloadText } from './Exchange.jsx'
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

export const words = (text) => text.match(/\S+/gu)?.length || 0

export function changedParagraphs(base, other) {
  const a = base.split('\n\n'),
    b = other.split('\n\n')
  let head = 0,
    tail = 0
  while (head < Math.min(a.length, b.length) && a[head] === b[head]) head++
  while (tail < Math.min(a.length, b.length) - head && a.at(-tail - 1) === b.at(-tail - 1)) tail++
  return [a.slice(head, a.length - tail).join('\n\n'), b.slice(head, b.length - tail).join('\n\n')]
}
// Render the Markdown as text and inline emphasis only. External content never
// creates a link, image request or executable element in the reader.
function Passage({ source, side, selected, select, readOnly }) {
  const doc = React.useMemo(() => parser.parse(source), [source])
  const segmenter = React.useMemo(
    () =>
      typeof Intl.Segmenter === 'function'
        ? new Intl.Segmenter(undefined, { granularity: 'sentence' })
        : null,
    [],
  )
  let first = true
  function render(block, path) {
    const children = []
    const type = block.type.name
    if (type === 'horizontal_rule') return <hr key={path} />
    if (type === 'code_block') return <pre key={path}>{block.textContent}</pre>
    if (!block.isTextblock) {
      block.forEach((child, _, i) => children.push(render(child, path + '.' + i)))
      const Tag =
        { bullet_list: 'ul', ordered_list: 'ol', list_item: 'li', blockquote: 'blockquote' }[type] || 'div'
      return <Tag key={path}>{children}</Tag>
    }
    const text = block.textBetween(0, block.content.size, '', (n) =>
      n.type.name === 'image' ? '[image]' : '\n',
    )
    if (type === 'heading') return <h4 key={path}>{text}</h4>
    const pieces = segmenter ? Array.from(segmenter.segment(text)) : [{ index: 0, segment: text }]
    return (
      <p key={path}>
        {pieces.map(({ index, segment }) => {
          const id = side + path + ':' + index
          const phrase = segment.trimEnd()
          if (!phrase) return segment
          const tabStop = selected?.side === side ? selected.id === id : first
          first = false
          const marks = []
          let pos = 0
          block.forEach((node, _, i) => {
            const raw = node.text ?? (node.type.name === 'image' ? '[image]' : '\n')
            const slice = raw.slice(Math.max(0, index - pos), Math.max(0, index + phrase.length - pos))
            pos += raw.length
            if (!slice) return
            const marked = node.marks.reduce(
              (part, mark) =>
                mark.type.name === 'strong' ? (
                  <strong>{part}</strong>
                ) : mark.type.name === 'em' ? (
                  <em>{part}</em>
                ) : mark.type.name === 'code' ? (
                  <code>{part}</code>
                ) : (
                  part
                ),
              slice,
            )
            marks.push(<React.Fragment key={i}>{marked}</React.Fragment>)
          })
          if (readOnly)
            return (
              <React.Fragment key={id}>
                {marks}
                {segment.slice(phrase.length)}
              </React.Fragment>
            )
          return (
            <React.Fragment key={id}>
              <button
                type="button"
                className="clause"
                tabIndex={tabStop ? 0 : -1}
                aria-keyshortcuts="ArrowUp ArrowDown ArrowLeft ArrowRight"
                aria-pressed={selected?.id === id}
                onClick={() => select(selected?.id === id ? null : { id, side, text: phrase })}
              >
                {marks}
              </button>
              {segment.slice(phrase.length)}
            </React.Fragment>
          )
        })}
      </p>
    )
  }
  return render(doc, '')
}

function SpecReturn({
  link,
  retry,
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
  const { part = null, merge = null, mode = 'changes' } = same ? reading : {}
  const mark = (patch) =>
    bookmark({
      url: link.url,
      token: link.token,
      before: brief,
      id: question.id,
      part,
      merge,
      mode,
      ...patch,
    })
  const local = brief.trimEnd(),
    remote = link.remote.body,
    shared = link.base?.body
  const [before, after] = changedParagraphs(local, remote)
  const conflict = shared != null && shared !== local && shared !== remote && link.sent?.trimEnd() !== local
  const protectedText = /\[\/?comment:|!\[|<embed|<figma/i.test(remote)
  const related = findings.filter((f) => f.origin === link.url)
  const unchanged = remote === local
  const selectable = !unchanged && (local !== before || remote !== after)
  const hasBase = shared != null && shared !== local && shared !== remote
  const left = mode === 'base' ? shared : mode === 'full' || unchanged ? local : before
  const right = mode === 'changes' && !unchanged ? after : remote
  const body = merge ?? remote
  const topic = part?.text || after || before || question.prompt
  const focusReader = (e) => {
    if (!e.target.classList.contains('clause') || e.ctrlKey || e.altKey || e.metaKey) return
    const col = e.target.closest('section')
    const clauses = Array.from(col.querySelectorAll('.clause'))
    const i = clauses.indexOf(e.target)
    const other =
      e.key === 'ArrowRight'
        ? col.nextElementSibling
        : e.key === 'ArrowLeft'
          ? col.previousElementSibling
          : null
    const next = other
      ? Array.from(other.querySelectorAll('.clause'))[i] || other.querySelector('.clause')
      : e.key === 'ArrowDown'
        ? clauses[i + 1]
        : e.key === 'ArrowUp'
          ? clauses[i - 1]
          : null
    if (!next) return
    e.preventDefault()
    const dest = next.closest('section')
    dest.querySelector('.clause[tabindex="0"]')?.setAttribute('tabindex', '-1')
    next.tabIndex = 0
    next.focus()
  }
  function discuss() {
    grill(topic, part?.side === 'local' ? undefined : link.url)
  }
  return (
    <>
      <div className="spec-reader" key={mode}>
        {(selectable || hasBase) && (
          <div className="reading-modes" aria-label="Comparison view" role="group">
            {[
              ['changes', 'Changes'],
              ['full', 'Full text'],
              ...(hasBase ? [['base', 'Last shared']] : []),
            ].map(([id, label]) => (
              <button
                key={id}
                aria-pressed={mode === id}
                disabled={merge != null}
                onClick={() => mark({ mode: id, part: null })}
              >
                {label}
              </button>
            ))}
          </div>
        )}
        {retry && <p role="status">Compare your unsaved draft with the latest Spec before saving.</p>}
        {conflict && <p role="alert">Both versions changed. Compare with the last shared wording.</p>}
        {unchanged && <p>Working brief and Spec match. Decisions stay in Workshop.</p>}
        <div className="passages" onKeyDown={focusReader}>
          {!unchanged && (
            <section>
              <small>{mode === 'base' ? 'Last shared wording' : retry ? 'Your draft' : 'In the brief'}</small>
              <Passage
                source={left || 'No prior wording'}
                side="local"
                selected={part}
                readOnly={!!retry || merge != null}
                select={(part) => mark({ part })}
              />
            </section>
          )}
          <section className="incoming">
            <small>
              {merge != null
                ? 'Editing returned Markdown'
                : unchanged
                  ? 'Shared wording'
                  : 'Proposed in Figma'}
            </small>
            {merge != null ? (
              <textarea
                autoFocus
                rows={11}
                aria-label="Reconciled Spec"
                value={merge}
                maxLength={12000}
                onChange={(e) => mark({ merge: e.target.value })}
              />
            ) : (
              <Passage
                source={right || 'Passage removed'}
                side="remote"
                selected={part}
                readOnly={!!retry || merge != null}
                select={(part) => mark({ part })}
              />
            )}
          </section>
        </div>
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
      </div>
      <div className="spec-bar">
        <span className="selection-scope" aria-live="polite">
          {part ? (
            <>
              <b>{part.side === 'local' ? 'Brief' : 'Figma'}</b> “{part.text}”
            </>
          ) : merge != null ? (
            'Review the edited wording.'
          ) : retry ? (
            'Choose the wording to review.'
          ) : (
            'Select a sentence to discuss it.'
          )}
        </span>
        <div className={retry && merge == null ? 'spec-actions retry' : 'spec-actions'}>
          {merge != null ? (
            <button onClick={() => mark({ merge: null })}>Cancel edit</button>
          ) : (
            <>
              {part && (
                <button className="quiet" onClick={() => mark({ part: null })}>
                  Clear
                </button>
              )}
              <button
                className="quiet"
                hidden={!!retry}
                disabled={locked || topic.length > 3000}
                onClick={() => ask(part ? topic : after ? topic : 'Removed in Figma: ' + before)}
              >
                Ask agent
              </button>
              {!part && !unchanged && (
                <button
                  className="quiet"
                  onClick={() => mark({ merge: protectedText ? brief : remote, mode: 'full' })}
                >
                  Edit wording
                </button>
              )}
              <button className={part ? 'primary' : ''} hidden={!!retry} disabled={locked} onClick={discuss}>
                {part ? 'Grill sentence' : unchanged ? 'Grill wording' : 'Grill this change'}
              </button>
            </>
          )}
          {retry && merge == null && <button onClick={() => stage(brief, link.token)}>Keep mine</button>}
          {(!part || retry) && !unchanged && (
            <button
              className={retry && merge == null ? '' : 'primary'}
              disabled={
                (locked && !retry) ||
                !body.trim() ||
                body.length > 12000 ||
                body === brief ||
                (protectedText && merge == null)
              }
              onClick={() => stage(body, link.token)}
            >
              {merge != null ? 'Review my edit →' : retry ? 'Use Figma' : 'Review in brief →'}
            </button>
          )}
        </div>
      </div>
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
          <div className="context-links">
            {open.length > 0 && (
              <button className="quiet" onClick={props.objections}>
                {open.length} team {open.length === 1 ? 'note' : 'notes'}
              </button>
            )}
            {q.options && <button className="quiet" onClick={compare}>
              {local ? 'Finish in Grill →' : 'Test outcomes →'}
            </button>}
          </div>
        </div>
        <h3>{q.prompt}</h3>
        {q.picked ? (
          <p className="working-answer">{choice(q)}</p>
        ) : (
          data.base.summary && <p className="exchange-goal">{data.base.summary}</p>
        )}
        {local && <p>Review and send your answers in Grill before bringing changes into the brief.</p>}
        {dirty && !props.staged && <p>Save the draft before asking the agent or sharing changes.</p>}
      </section>
      <Target key={kind + props.question.id} kind={kind} select={select} {...props} />
    </div>
  )
}
function Target({
  kind,
  select,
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
  scope,
  setScope,
  staged,
  reading,
  bookmark,
}) {
  const findings = (data.focused || []).filter((f) => f.question === question.id)
  const spec = kind === 'spec'
  const [showCopy, chooseCopy] = useState(reading?.copy || false)
  const [manage, managing] = useState(false)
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
        section: sectionId,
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
      if (r.preview || r.drift || p.action === 'pull') managing(false)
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
      if (p.action === 'write') {
        chooseCopy(!!r.link.proposal)
        say(
          r.link.proposal
            ? 'Created a review copy. The original Spec stays linked.'
            : 'Published and checked against Figma.',
        )
      }
      if (p.action === 'pull') say('Checked just now. Your answers are unchanged.')
      if (p.action === 'unlink') {
        managing(false)
        chooseCopy(false)
        confirmUnlink(false)
        setURL('')
        setScope(null)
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
  const summary = useRef()
  useEffect(() => {
    if (preview?.direct) summary.current?.focus()
  }, [preview?.id])
  const priorAgent = useRef(data.briefEdit)
  useEffect(() => {
    if (data.briefEdit && !priorAgent.current && link?.remote && !preview && !busy) latest.current('pull')
    priorAgent.current = data.briefEdit
  }, [data.briefEdit])
  const copy = link?.proposal
  const comparingCopy = !!(showCopy && copy && !copy.stale && !link.uncertain)
  const comparison = comparingCopy ? copy : link
  const remote = link?.remote
  const name = spec ? 'Spec' : 'section'
  const standalone =
    spec && /^https:\/\/(?:www\.)?figma\.com\/(?:specs?|figspec)\//i.test(link?.url || url.trim())
  const parts = React.useMemo(() => (standalone && link ? sections(brief) : []), [standalone, !!link, brief])
  const priorImport =
    standalone && link && data.rounds.findLast((r) => r.via === link.url && r.revision > (link.version || 0))
  const sectionId =
    staged && staged.viaUrl === comparison?.url
      ? staged.section || ''
      : standalone && link
        ? scope?.url === link.url
          ? scope.id
          : (priorImport?.sectionId ?? link.section ?? '')
        : ''
  const range = sectionId ? parts.find((part) => !part.disabled && part.id === sectionId) : locate(brief, '')
  const localText = range?.text || ''
  function stageReturn(text, token) {
    try {
      const next = spliceSection(brief, range, text)
      if (next.length > 250000)
        throw Error('This would exceed the brief limit. Shorten the returned text first.')
      bookmark(null)
      stage(next, token, sectionId, comparison.url)
    } catch (error) {
      fail(error.message)
    }
  }
  const retry =
    staged &&
    comparison &&
    staged.viaUrl === comparison.url &&
    staged.via !== comparison.token &&
    (staged.section || '') === sectionId &&
    !busy &&
    !link.uncertain &&
    !comparison.stale
  const editing = reading?.merge != null && reading.url === comparison?.url
  const outdated = editing && (reading.token !== comparison.token || reading.before !== localText)
  const available = spec
    ? !!range && remote?.body !== localText.trimEnd() && (!copy || copy.stale || copy.sent !== brief)
    : notes.some(
        (n) =>
          n.question === question.id &&
          n.shareWithFigJam !== false &&
          n.disposition !== 'Addressed' &&
          !link?.sent?.includes(n.id) &&
          !remote?.cards.some((c) => c.text === n.text) &&
          !(link && n.origin?.split('?')[0] === link.url.split('?')[0]),
      )
  const picks = data.base.questions.filter((q) => q.picked).map((q) => q.id)
  const change = preview?.direct ? preview.body.change : null
  const specTitle = remote?.header?.trim().replace(/^# /, '') || 'Untitled Spec'
  const writeLabel = standalone
    ? 'Preview update to this Spec'
    : spec
      ? 'Preview separate review copy'
      : 'Preview sending notes to FigJam'
  return (
    <>
      <div className="exchange-tools">
        <div className="options native-tabs">
          <button
            aria-label="Figma Spec · Review wording"
            aria-pressed={kind === 'spec'}
            onClick={() => select('spec')}
          >
            Spec
          </button>
          <button
            aria-label="FigJam · Gather ideas"
            aria-pressed={kind === 'jam'}
            onClick={() => select('jam')}
          >
            FigJam
          </button>
        </div>
        {link && (
          <div className="native-link">
            {copy && !copy.stale && !link.uncertain && (
              <button
                disabled={!!busy}
                onClick={() => {
                  chooseCopy(!comparingCopy)
                  show(null)
                  managing(false)
                }}
              >
                {comparingCopy ? 'Compare original' : 'Compare review copy'}
              </button>
            )}
            <a
              href={comparingCopy ? copy.url : link.url}
              target="_blank"
              rel="noreferrer"
              onClick={() => {
                visit(true)
                show(null)
              }}
            >
              {comparingCopy ? 'Open copy' : spec ? 'Open in Figma' : 'Open FigJam'} ↗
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
            <button
              hidden={!!staged}
              disabled={editing || !!staged}
              aria-pressed={manage}
              onClick={() => {
                show(null)
                managing(!manage)
              }}
            >
              {manage ? 'Back to review' : spec ? 'Send to Figma' : 'Send to FigJam'}
            </button>
          </div>
        )}
      </div>
      {!link && (
        <p>
          {spec
            ? 'Share the saved brief for a wording review. Decisions and conversation stay here.'
            : 'Give the team the question and its stakes. New notes come back for review.'}
        </p>
      )}
      {!link && busy !== 'status' && (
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
            {spec
              ? 'Link a standalone Spec to edit it here, or choose a Design or FigJam canvas for a review copy.'
              : 'Read a section by its link or share notes on a board.'}
          </p>
          <div className="options">
            <button disabled={!!busy || !url.trim()} onClick={() => request('pull')}>
              Read existing {name}
            </button>
            {!standalone && (
              <button disabled={!!busy || locked || !url.trim()} onClick={() => request('preview')}>
                Preview new {name}
              </button>
            )}
          </div>
        </>
      )}
      {copy?.stale && (
        <p role="alert">
          {copy.missing
            ? 'Review copy unavailable.'
            : 'The original changed. Reconcile it before sharing a fresh copy.'}
        </p>
      )}
      {standalone && link && (parts.length > 0 || sectionId) && !preview && (
        <label className="spec-scope">
          Compare with
          <select
            value={sectionId}
            disabled={!!busy || (editing && !outdated) || !!staged}
            onChange={(e) => {
              setScope({ url: link.url, id: e.target.value })
              bookmark(null)
              fail('')
              say('')
            }}
          >
            <option value="">Whole brief</option>
            {!range && (
              <option disabled value={sectionId}>
                Choose a section again
              </option>
            )}
            {parts.map((part, i) => (
              <option key={i} value={part.id} disabled={part.disabled}>
                {part.label}
                {part.disabled ? ' (empty or repeated)' : ''}
              </option>
            ))}
          </select>
        </label>
      )}
      {!range && (
        <p role="alert">The section is missing or ambiguous. Choose a unique heading to continue.</p>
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
      {spec &&
        !manage &&
        !preview &&
        remote &&
        comparison.remote.body !== localText.trimEnd() &&
        picks.length > 0 && <p>Saving a change reopens {picks.join(', ')} for review.</p>}
      {outdated && !manage && !preview && (
        <div role="alert">
          The document changed while you were editing. Your unfinished text is still here.
          <button onClick={() => downloadText('my-wording.md', reading.merge)}>Download my wording</button>
          {range && (
            <button onClick={() => bookmark({ ...reading, token: comparison.token, before: localText })}>
              Resume editing
            </button>
          )}
          <button onClick={() => bookmark(null)}>Discard my wording</button>
        </div>
      )}
      {remote && range && !manage && !preview && !outdated && (
        <div className="native-review">
          {spec ? (
            <SpecReturn
              retry={retry}
              agent={data.briefEdit}
              key={comparison.token + sectionId}
              link={comparison}
              locked={locked || link.uncertain || !!busy}
              bookmark={(value) => bookmark({ ...value, copy: comparingCopy })}
              brief={localText}
              stage={stageReturn}
              {...{ ask, grill, findings, reading, question }}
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
            Outbound · v{preview.version} ·{' '}
            {preview.direct
              ? 'Update linked Spec'
              : preview.proposal
                ? 'Separate review copy'
                : preview.create
                  ? 'New ' + name
                  : 'Append to ' + name}
          </small>
          {change ? (
            <>
              <h3 ref={summary} tabIndex={-1}>
                {change.entire ? 'Replace the entire body of ' : 'Update '}“{specTitle}”
              </h3>
              <p className="send-target">
                <a target="_blank" rel="noreferrer" href={preview.url}>
                  {preview.url}
                </a>
              </p>
            </>
          ) : (
            <p>{preview.url}</p>
          )}
          {spec ? (
            <>
              {preview.proposal && (
                <p>
                  This creates a separate Spec on the same canvas. The original and its comments stay
                  untouched. Team edits to the copy come back for review.
                </p>
              )}
              {preview.direct ? (
                <>
                  <p>
                    {change.entire ? 'Entire Spec body' : 'Edited passage'} · {words(change.oldText)} words
                    replaced with {words(change.newText)}. Workshop keeps a local copy of the previous
                    Markdown.
                  </p>
                  <div className="word-change">
                    <small>Removed from Figma</small>
                    <del>{change.oldText}</del>
                    <small>Added from {range?.label}</small>
                    <ins>{change.newText}</ins>
                  </div>
                </>
              ) : (
                <pre>{preview.body.content}</pre>
              )}
            </>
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
              {preview.direct
                ? change.entire
                  ? 'Replace entire Spec body'
                  : 'Update linked Spec'
                : preview.proposal
                  ? 'Create review copy'
                  : 'Publish to Figma'}
            </button>
            <button disabled={!!busy} onClick={() => show(null)}>
              Cancel
            </button>
          </div>
        </div>
      )}
      {link && manage && !preview && (
        <div className="native-footer">
          <h3>
            {standalone
              ? 'Update this Spec'
              : spec
                ? 'Share a separate review copy'
                : 'Share new sticky notes'}
          </h3>
          <p>
            {standalone
              ? 'Review the exact wording before updating the linked document.'
              : spec
                ? 'The team can edit the copy. Your original stays intact.'
                : 'Only new notes selected for FigJam will be added.'}
          </p>
          {copy && (
            <p>
              <a href={copy.url} target="_blank" rel="noreferrer">
                Review copy · v{copy.version} ↗
              </a>
            </p>
          )}
          {remote && (
            <span>
              {remote.header?.trim().replace(/^# /, '') || 'Section ' + remote.id}
              {link.version && ' · Shared v' + link.version} · Checked{' '}
              {new Date(link.checked).toLocaleTimeString()}
            </span>
          )}
          {range && !available && <p>There are no new changes to share.</p>}
          {remote && available && (
            <button
              disabled={!!busy || locked || link.uncertain || (spec && data.conflicts.length > 0)}
              onClick={() => request('preview')}
            >
              {writeLabel}
            </button>
          )}
          {link.recovery && (
            <button onClick={() => downloadText('before-workshop-update.md', link.recovery)}>
              Download Spec before last update attempt
            </button>
          )}
          <div className="connection">
            {link.previous?.map(({ url, version }) => (
              <p key={url}>
                <a href={url} target="_blank" rel="noreferrer">
                  Earlier review copy · v{version} ↗
                </a>
              </p>
            ))}
            {unlink ? (
              <>
                <p>
                  Forget the saved comparison and link?{' '}
                  {link.recovery && 'This also deletes the local recovery copy. '}Workshop and Figma content
                  will remain.
                </p>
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
          </div>
        </div>
      )}
    </>
  )
}
