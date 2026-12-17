import fs from 'node:fs'
import { createHash, randomUUID } from 'node:crypto'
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
// Preserve the title and untouched blocks, and require a unique literal match.
export function surgical(markdown, brief) {
  const { header, body } = bodyOf(markdown)
  if (!header) throw Error('Use a Spec with an H1 title.')
  if (body === brief.trimEnd()) throw Error('The saved brief already matches this Spec.')
  if (!body) return { oldText: header.trimEnd(), newText: header.trimEnd() + '\n\n' + brief }
  const left = body.split('\n'),
    right = brief.trimEnd().split('\n')
  let a = 0,
    b = 0
  while (a < Math.min(left.length, right.length) && left[a] === right[a]) a++
  while (b < Math.min(left.length, right.length) - a && left.at(-b - 1) === right.at(-b - 1)) b++
  for (;;) {
    const oldText = left.slice(a, left.length - b).join('\n'),
      newText = right.slice(a, right.length - b).join('\n')
    if (oldText.trim() && markdown.indexOf(oldText) === markdown.lastIndexOf(oldText)) {
      if (/\[\/?comment:|!\[|<embed|<figma/i.test(oldText) || /\[\/?comment:/i.test(markdown))
        throw Error('Protected comments or embeds. Edit this passage in Figma to preserve its anchors.')
      return { oldText, newText }
    }
    if (a) a--
    else if (b) b--
    else throw Error('Could not isolate a unique passage. Edit in Figma first.')
  }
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
function outgoing(state, kind, q, link) {
  const title = kind === 'jam' ? q.id + ' · ' + q.prompt : state.base.title
  if (kind === 'spec') {
    const brief = state.brief.trimEnd()
    if (/(?:localhost|127\.0\.0\.1|file:\/\/|\/Users\/|\/home\/|!\[|<img|\[\/?comment:)/i.test(brief))
      throw Error('Remove private paths, comment markers and embedded images from the shared prose first.')
    return link
      ? { before: link.remote.markdown, change: surgical(link.remote.markdown, brief) }
      : { title, content: '# ' + title.replace(/[\r\n]+/g, ' ') + '\n\n' + brief }
  }
  const items = (state.notes || [])
    .filter(
      (n) =>
        n.question === q.id &&
        n.disposition !== 'Addressed' &&
        !link?.sent?.includes(n.id) &&
        !(link && n.origin?.split('?')[0] === link.url.split('?')[0]) &&
        !link?.remote.cards.some((c) => c.text === n.text),
    )
    .map(({ id, text, disposition }) => ({ id, text, disposition }))
  if (!items.length && link) throw Error('No new local notes for this question.')
  if (items.length + (link?.remote.cards.length || 0) > 120) throw Error('Limit the section to 120 stickies.')
  return {
    title,
    items,
    ...(link
      ? { before: link.remote.cards }
      : {
          intro: [q.situation, q.why].filter(Boolean).join(' '),
          invitation: 'Add one sticky with a risk or a rule to test. The team will review it in Workshop.',
        }),
  }
}
function read(file) {
  return JSON.parse(fs.readFileSync(file, 'utf8'))
}
function store(file, value) {
  const temp = file + '.' + randomUUID()
  fs.writeFileSync(temp, JSON.stringify(value), { mode: 0o600, flag: 'wx' })
  fs.renameSync(temp, file)
}
export async function exchange(dir, request, connect = connectFigma) {
  const { kind, question, action, url, token, key } = request
  if (!['spec', 'jam'].includes(kind) || typeof question !== 'string' || !/^Q[1-9]\d*$/.test(question))
    throw Error('Unknown exchange.')
  const scope = scopeOf(kind, question)
  const file = dir + '/native-' + scope + '.json'
  const state = read(dir + '/state.json')
  const q = state.base.questions.find((x) => x.id === question)
  if (!q || state.ended) throw Error('Choose a saved question in an active session.')
  const link = fs.existsSync(file) ? read(file) : null
  if (
    link &&
    kind === 'spec' &&
    !link.uncertain &&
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
    if (action === 'preview') {
      if (link?.uncertain) throw Error(pendingError)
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
          const next = { ...link, remote: fresh, checked: new Date().toISOString(), token: randomUUID() }
          store(file, next)
          plans.delete(file)
          return { link: next, drift: true }
        }
      }
      const body = outgoing(state, kind, q, link)
      const preview = { id: randomUUID(), url: link?.url || root, version: state.n, body, create: !link }
      plans.set(file, { preview, stamp: digest([link, key, question, body]), until: Date.now() + 300000 })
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
        plan.stamp !== digest([link, key, question, outgoing(state, kind, q, link)])
      )
        throw Error('Preview expired. Review the exact changes again.')
      body = plan.preview.body
    }
    const input = { ...common, action: write ? (link ? 'update' : 'create') : 'read', ...body }
    let attempted = false
    let value
    try {
      value = await execute(target, input, connect, () => {
        guard()
        if (write) {
          attempted = true
          store(file, { ...link, url: link?.url || root, token: randomUUID(), uncertain: true })
        }
      })
      const remote = checkRemote(value, kind, node)
      const same = link?.remote && digest(link.remote) === digest(remote)
      const next = {
        ...link,
        url: deepLink(root, remote.id),
        remote,
        token: same && !write ? link.token : randomUUID(),
        uncertain: false,
        checked: new Date().toISOString(),
      }
      try {
        guard()
      } catch (error) {
        if (write) store(file, { ...next, uncertain: true })
        throw error
      }
      if (write) {
        if (kind === 'spec' && remote.body !== state.brief.trimEnd()) {
          store(file, { ...next, uncertain: true })
          throw Error('Figma normalized the wording. Read it before continuing.')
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
          next.sent = state.brief
          next.base = remote
        }
        next.version = state.n
      } else if (kind === 'spec' ? remote.body === state.brief.trimEnd() : !link?.base) {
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
