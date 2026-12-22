import { readOutput } from './publication.mjs'
import { subject } from './subjects.mjs'
import fs from 'node:fs'
import { createHash, randomUUID } from 'node:crypto'
import { checkSpec, checkFigJam } from './figma-content.mjs'
import { connectFigma } from './figma-client.mjs'

const digest = (value) => createHash('sha256').update(JSON.stringify(value)).digest('hex')
const nodeId = /^\d+:\d+$/
const scopeOf = (kind, question) => (kind === 'spec' ? 'spec' : 'jam-' + question)
const active = new Set()
const plans = new Map()
const pendingError =
  'Write unverified. Inspect Figma and check for changes before writing again. For a new object, link the node Figma created instead of repeating the write.'
export function destination(raw, kind) {
  let u
  try {
    u = new URL(raw)
  } catch {}
  const [, type, fileKey] = u?.pathname.split('/') || []
  const node = u?.searchParams.get('node-id')?.replace('-', ':') || ''
  if (
    !u ||
    u.protocol !== 'https:' ||
    !['www.figma.com', 'figma.com'].includes(u.host) ||
    u.username ||
    u.password ||
    !['board', 'design', 'spec', 'specs', 'figspec'].includes(type) ||
    (kind === 'jam' && type !== 'board') ||
    !/^[a-zA-Z0-9]{22,128}$/.test(fileKey) ||
    (node && !nodeId.test(node))
  )
    throw Error('Paste an HTTPS Figma file or node link. Stickies need a FigJam board.')
  const root = 'https://www.figma.com/' + type + '/' + fileKey
  return { fileKey, node, root, board: type === 'board', standalone: !['board', 'design'].includes(type) }
}
const deepLink = (root, id) => root + '?node-id=' + id.replace(':', '-')
function object(r) {
  if (!r?.isError)
    try {
      return r.structuredContent?.workshop || r.structuredContent?.sessionId || r.structuredContent?.problem
        ? r.structuredContent
        : JSON.parse(r.content[0].text)
    } catch {}
  throw Error('Figma did not confirm this operation. Check the file, permissions and MCP connection.')
}
function bodyOf(markdown) {
  const header = /^# [^\n]*(?:\n+|$)/.exec(markdown)?.[0] || ''
  return { header, body: markdown.slice(header.length).trimEnd() }
}
// Match the reviewed document inside Figma's edit operation. Only the changed lines
// are replaced. The matcher can include a terminal newline omitted by getContent.
export function specChange(markdown, brief, title) {
  const { header, body } = bodyOf(markdown)
  if (!header) throw Error('The Spec needs an H1 title.')
  const next = brief.trimEnd()
  if (!next || body === next) throw Error('No changed wording to send.')
  const prior = body.split('\n'),
    updated = next.split('\n')
  let head = 0,
    tail = 0
  while (head < Math.min(prior.length, updated.length) && prior[head] === updated[head]) head++
  while (
    head + tail < Math.min(prior.length, updated.length) &&
    prior.at(-1 - tail) === updated.at(-1 - tail)
  )
    tail++
  let oldText, newText, offset
  if (body) {
    while (true) {
      oldText = prior.slice(head, prior.length - tail).join('\n')
      newText = updated.slice(head, updated.length - tail).join('\n')
      if (oldText.trim() && newText.trim()) break
      if (head) head--
      else if (tail) tail--
      else throw Error('Cannot isolate the edited passage.')
    }
    offset = header.length + prior.slice(0, head).join('\n').length + (head ? 1 : 0)
  } else {
    oldText = header.replace(/\n+$/, '')
    newText = (oldText.trim() === '#' ? '# ' + title : oldText) + '\n\n' + next
    offset = 0
  }
  if (/\[\/?comment:|!\[|<embed|<figma/i.test(oldText) || /\[\/?comment:/i.test(markdown))
    throw Error('This edit may move comments or embeds. Resolve those anchors in Figma first.')
  if (/\$[&$`'0-9<]/.test(newText))
    throw Error('This passage contains replacement markers. Edit those lines in Figma.')
  const prefix = markdown.slice(0, offset)
  const suffix = markdown.slice(offset + oldText.length)
  const escape = (text) =>
    text
      .replace(/[.*+?^${}()|[\]\\/]/g, '\\$&')
      .replace(/\n/g, '\\n')
      .replace(/\r/g, '\\r')
  const pattern = '/(?<=^' + escape(prefix) + ')' + escape(oldText) + '(?=' + escape(suffix) + '\\n?$)/'
  if (markdown.length - oldText.length + newText.length > 16000)
    throw Error('The resulting Spec is too long to verify. Shorten the brief before sharing.')
  return { pattern, newText, oldText, entire: !!body && body === oldText }
}

function checkRemote(value, kind, node) {
  if (!value || !nodeId.test(value.id) || (node && value.id !== node))
    throw Error('Figma returned a different node.')
  if (kind === 'spec') {
    if (typeof value.markdown !== 'string' || value.markdown.length > 16000 || value.more)
      throw Error('Spec too large or incomplete. Use a dedicated working Spec.')
    return { id: value.id, markdown: value.markdown, ...bodyOf(value.markdown) }
  }
  if (
    !Array.isArray(value.cards) ||
    value.cards.length > 120 ||
    value.cards.some((c) => !nodeId.test(c.id) || typeof c.text !== 'string' || c.text.length > 4000) ||
    new Set(value.cards.map((c) => c.id)).size !== value.cards.length
  )
    throw Error('Select a smaller section with up to 120 identifiable sticky notes.')
  return { id: value.id, cards: value.cards.map(({ id, text }) => ({ id, text })) }
}
async function execute(target, input, connect, guard) {
  const c = await connect()
  try {
    const { sessionId } = object(
      await c.callTool({
        name: 'create_session',
        arguments: {
          fileKey: target.fileKey,
          description: 'Workshop · review the linked ' + (input.kind === 'jam' ? 'FigJam section' : 'Spec'),
        },
      }),
    )
    if (!sessionId) throw Error('Figma did not start a session.')
    guard()
    const response = object(await c.workshop(target.fileKey, sessionId, input, target.board))
    if (response.problem)
      throw Error(
        {
          mismatch: 'Spec changed or the passage did not match. Read the latest wording before retrying.',
          disabled: 'Specs are disabled on this Figma plan.',
          target: 'Choose a native Spec document or FigJam section link.',
          changed: 'Figma changed. Check for changes and review before publishing.',
        }[response.problem] || 'Figma could not verify the target.',
      )
    return response.workshop
  } finally {
    c.close()
  }
}
function outgoing(state, kind, q, link, selected) {
  const title = kind === 'jam' ? q.id + ' · ' + q.prompt : state.base.title
  if (kind === 'spec') {
    const brief = selected.trimEnd()
    const direct = link && destination(link.url, kind).standalone
    const label = (link && !direct ? 'Review v' + state.n + ' · ' : '') + title.replace(/[\r\n]+/g, ' ')
    checkSpec({ title: label, brief })
    const body = { title: label, content: '# ' + label + '\n\n' + brief }
    if (!link) return body
    if (direct)
      return { before: link.remote.markdown, change: specChange(link.remote.markdown, brief, label) }
    if (link.remote.body === brief) throw Error('The saved brief already matches this Spec.')
    return { ...body, before: link.remote.markdown }
  }
  const items = (state.notes || [])
    .filter(
      (n) =>
        n.question === q.id &&
        n.shareWithFigJam !== false &&
        n.disposition !== 'Addressed' &&
        !link?.sent?.includes(n.id) &&
        !(link && n.origin?.split('?')[0] === link.url.split('?')[0]) &&
        !link?.remote.cards.some((c) => c.text === n.text),
    )
    .map(({ id, text, disposition }) => ({ id, text, disposition }))
  if (!items.length && link) throw Error('No new local notes for this question.')
  if (items.length + (link?.remote.cards.length || 0) > 120) throw Error('Limit the section to 120 stickies.')
  const body = {
    title,
    items,
    ...(link
      ? { before: link.remote.cards }
      : {
          intro: [q.situation, q.why].filter(Boolean).join(' '),
          invitation: 'Add one sticky with a risk or a rule to test. The team will review it in Workshop.',
        }),
  }
  checkFigJam(body)
  return body
}
function read(file) {
  return JSON.parse(readOutput(file))
}
function store(file, value) {
  const temp = file + '.' + randomUUID()
  fs.writeFileSync(temp, JSON.stringify(value), { mode: 0o600, flag: 'wx' })
  fs.renameSync(temp, file)
}
export async function exchange(dir, request, connect = connectFigma) {
  const { kind, question, action, url, token, key } = request
  if (!['spec', 'jam'].includes(kind) || typeof question !== 'string' || !/^(?:Brief|[QS][1-9]\d*)$/.test(question))
    throw Error('Unknown exchange.')
  const scope = scopeOf(kind, question)
  const file = dir + '/native-' + scope + '.json'
  const state = read(dir + '/state.json')
  const q = subject(state.base, question)
  if (!q || state.ended) throw Error('Choose a saved question in an active session.')
  const link = fs.existsSync(file) ? read(file) : null
  if (
    link &&
    kind === 'spec' &&
    !link.uncertain &&
    !link.section &&
    link.remote.body === state.brief.trimEnd() &&
    link.sent !== state.brief
  ) {
    link.base = link.remote
    link.sent = state.brief
    if (!active.has(file)) store(file, link)
  }
  if (action === 'status') return { link }
  if (active.has(file)) throw Error('A Figma operation is already in progress.')
  active.add(file)
  try {
    const guard = () => {
      const now = read(dir + '/state.json')
      if (now.ended || now.key !== key)
        throw Error('Workshop changed. Reopen Figma exchange for the latest draft.')
      if (
        ['write', 'preview'].includes(action) &&
        (now.pending || now.draft || now.followUp?.kind === 'pending')
      )
        throw Error('Finish the agent review before publishing.')
    }
    guard()
    if (action === 'unlink') {
      if (!link || token !== link.token) throw Error('Link changed. Reopen exchange.')
      fs.unlinkSync(file)
      plans.delete(file)
      return { link: null }
    }
    const target = destination(link?.url || url, kind)
    const { node, root, standalone } = target
    const common = { kind, node, standalone }
    const section = request.section || ''
    let selected = state.brief
    if (section && ['preview', 'write'].includes(action)) {
      if (!link || !standalone || kind !== 'spec') throw Error('Link a standalone Spec first.')
      const { locate } = await import('./sections.mjs')
      const range = locate(state.brief, section)
      if (!range) throw Error('The selected section changed. Choose a unique heading again.')
      selected = range.text
    }
    if (action === 'preview') {
      if (link?.uncertain) throw Error(pendingError)
      if (
        !link?.proposal?.missing &&
        link?.proposal?.sent === state.brief &&
        link.proposal.source === digest(link.remote)
      )
        throw Error('A review copy already exists for this wording. Check that copy before sharing again.')
      if (kind === 'spec' && state.wording?.length) {
        const { mismatches } = await import('./brief.mjs')
        if (mismatches(state).length) throw Error('Resolve the conflicting brief before sharing it.')
      }
      if (!link && (node || standalone))
        throw Error(
          'Read the existing node first, or paste a board or Design file URL without a node to create.',
        )
      if (link && link.token !== token) throw Error('Check for changes before publishing.')
      if (link) {
        const fresh = checkRemote(
          await execute(target, { ...common, action: 'read' }, connect, guard),
          kind,
          node,
        )
        guard()
        if (digest(fresh) !== digest(link.remote)) {
          const next = {
            ...link,
            remote: fresh,
            ...(link.proposal && { proposal: { ...link.proposal, stale: true } }),
            checked: new Date().toISOString(),
            token: randomUUID(),
          }
          store(file, next)
          plans.delete(file)
          return { link: next, drift: true }
        }
      }
      const body = outgoing(state, kind, q, link, selected)
      const preview = {
        proposal: !!link && kind === 'spec' && !standalone,
        direct: !!link && kind === 'spec' && standalone,
        id: randomUUID(),
        url: link?.url || root,
        version: state.n,
        body,
        create: !link,
      }
      plans.set(file, {
        preview,
        stamp: digest([link, key, question, section, body]),
        until: Date.now() + 300000,
      })
      return { link, preview }
    }
    const write = action === 'write'
    if (!write && action !== 'pull') throw Error('Unknown Figma action.')
    if (!write && !node && !standalone)
      throw Error('Copy a Spec or section link with a node ID, or create a new one here.')
    let body = {}
    if (write) {
      const plan = plans.get(file)
      plans.delete(file)
      if (
        !plan ||
        plan.until < Date.now() ||
        plan.preview.id !== token ||
        plan.preview.url !== (link?.url || root) ||
        link?.uncertain ||
        plan.stamp !== digest([link, key, question, section, outgoing(state, kind, q, link, selected)])
      )
        throw Error('Preview expired. Review the exact changes again.')
      body = plan.preview.body
    }
    // Persist the preimage even when the connection drops before the receipt.
    const recovery = write && standalone ? { recovery: link.remote.markdown } : {}
    const proposing = write && kind === 'spec' && !!link && !standalone
    const inspect = !write && kind === 'spec' && link?.proposal?.remote.id
    const input = {
      ...common,
      action: !write ? 'read' : proposing ? 'propose' : link ? 'update' : 'create',
      ...body,
    }
    if (inspect) input.proposal = inspect
    let attempted = false
    let value
    try {
      value = await execute(target, input, connect, () => {
        guard()
        if (write) {
          attempted = true
          store(file, { ...link, ...recovery, url: link?.url || root, token: randomUUID(), uncertain: true })
        }
      })
      if (proposing) {
        const copy = checkRemote(value, kind)
        if (copy.id === node) throw Error('Figma did not create a separate review copy.')
        const proposal = {
          url: deepLink(root, copy.id),
          remote: copy,
          base: copy,
          sent: state.brief,
          source: digest(link.remote),
          token: randomUUID(),
          version: state.n,
        }
        const previous = link.proposal
          ? [...(link.previous || []), { url: link.proposal.url, version: link.proposal.version }]
          : []
        const next = { ...link, token: randomUUID(), proposal, previous, uncertain: true }
        store(file, next)
        guard()
        const source = checkRemote(value.source, kind, node)
        next.remote = source
        next.checked = new Date().toISOString()
        store(file, next)
        if (digest(source) !== proposal.source)
          throw Error('Source changed. Your separate review copy needs comparison.')
        if (copy.body !== state.brief.trimEnd()) throw Error('Check the wording in the review copy.')
        next.uncertain = false
        store(file, next)
        return { link: next }
      }
      const remote = checkRemote(value, kind, node)
      const same = link?.remote && digest(link.remote) === digest(remote)
      const next = {
        ...link,
        ...recovery,
        url: deepLink(root, remote.id),
        remote,
        token: same && !write ? link.token : randomUUID(),
        uncertain: false,
        checked: new Date().toISOString(),
      }
      if (inspect && value.proposal) {
        const copy = checkRemote(value.proposal, kind, inspect)
        next.proposal = {
          ...link.proposal,
          remote: copy,
          token: digest(copy) === digest(link.proposal.remote) ? link.proposal.token : randomUUID(),
        }
      }
      if (next.proposal) {
        next.proposal.missing = !!inspect && !value.proposal
        next.proposal.stale = next.proposal.missing || digest(remote) !== next.proposal.source
      }
      try {
        guard()
      } catch (error) {
        if (write) store(file, { ...next, uncertain: true })
        throw error
      }
      if (write) {
        if (
          kind === 'spec' &&
          (remote.body !== selected.trimEnd() ||
            (standalone && link.remote.body && remote.header.trimEnd() !== link.remote.header.trimEnd()))
        ) {
          store(file, { ...next, uncertain: true })
          throw Error('Figma returned different wording. Compare the latest Spec before continuing.')
        }
        if (kind === 'jam') {
          const pairs = value.pairs
          if (
            !Array.isArray(pairs) ||
            !body.items.every((n) =>
              pairs.some(
                (p) => p.local === n.id && remote.cards.some((c) => c.id === p.id && c.text === n.text),
              ),
            )
          )
            throw Error('Sticky write unverified.')
          next.sent = [...(link?.sent || []), ...body.items.map((n) => n.id)]
          next.pairs = [...(link?.pairs || []), ...pairs]
          next.base = {
            id: remote.id,
            cards: [
              ...(link?.base?.cards || []),
              ...remote.cards.filter((c) => pairs.some((p) => p.id === c.id)),
            ],
          }
        } else {
          next.sent = selected
          next.section = section
          next.base = remote
        }
        next.version = state.n
      } else if (kind === 'spec' ? !link?.section && remote.body === state.brief.trimEnd() : !link?.base) {
        next.base = remote
        if (kind === 'spec') next.sent = state.brief
      }
      store(file, next)
      return { link: next }
    } catch (e) {
      if (attempted) throw Error(e.message + ' ' + pendingError)
      throw e
    }
  } finally {
    active.delete(file)
  }
}
