import { z } from 'zod/v4'
import { outcome, sticky } from './fields.mjs'

export function restorationKeys({ key, sequence, workspace, restoredRevision: marker }) {
  if (!workspace || !Number.isSafeInteger(sequence) || !marker || marker.to !== key ||
      marker.sequence !== sequence || typeof key !== 'string' || !key ||
      (marker.workspace !== undefined && marker.workspace !== workspace)) return
  let keys = marker.keys
  if (marker.previous !== undefined) {
    const prior = marker.previous
    if (keys !== undefined || !prior || prior.previous !== undefined || prior.keys !== undefined ||
        prior.workspace !== workspace || prior.sequence !== sequence || prior.to !== marker.from) return
    keys = [prior.from, marker.from]
  } else if (keys === undefined) keys = [marker.from]
  else if (marker.workspace !== workspace) return
  if (!Array.isArray(keys) || !keys.length || keys.at(-1) !== marker.from ||
      keys.some(value => typeof value !== 'string' || !value) ||
      new Set([...keys, key]).size !== keys.length + 1) return
  return keys
}

export function restores(current, next) {
  if (current.workspace !== next.workspace || current.sequence !== next.sequence) return false
  const keys = restorationKeys(next)
  const index = keys?.indexOf(current.key) ?? -1
  if (index < 0) return false
  const prior = restorationKeys(current)
  if (!prior) return current.restoredRevision === undefined
  const forward = new Set([...keys.slice(index + 1), next.key])
  return prior.every((key, i) => {
    const position = index - prior.length + i
    return position < 0 ? !forward.has(key) : keys[position] === key
  })
}

const field = z.string().max(800)
const revision = z.object({ key: z.uuid(), n: z.int().positive(), brief: z.string() })
const notes = z.array(sticky)
const passage = z.string().nullable()
const draft = z.object({
  key: z.uuid(),
  brief: z.string(),
  notes,
  baseBrief: z.string(),
  baseNotes: notes,
  section: z.string().optional(),
  via: z.string().optional(),
  viaUrl: z.string().optional(),
  earlier: z.array(z.string()).optional(),
  alternatives: z.tuple([passage, passage]).optional(),
  resolution: revision.extend({ text: passage }).optional(),
})
const grill = z.object({
  at: revision.extend({ prompt: z.string(), answer: z.string() }),
  value: outcome.extend({ topic: field, decision: field, example: field, reason: field }),
  recording: z.boolean(),
  message: field,
  edited: z.literal(true),
  prior: z.enum(['', 'notes', 'figma', 'handoff']),
  kind: z.enum(['spec', 'jam']),
  card: z.string().nullable(),
  scope: z.object({ url: z.string(), id: z.string() }).nullable(),
})
const entry = z.object({
  workspace: z.uuid(),
  at: z.number(),
  draft: draft.optional(),
  grill: grill.optional(),
  interview: z.object({
    key: z.uuid(),
    decision: z.string(),
    textMode: z.boolean(),
    edits: z.array(z.object({
      id: z.string(),
      answer: z.int().min(-1).max(3),
      label: z.string().max(1000).optional(),
      other: field.optional(),
      picked: z.boolean(),
    })),
  }).optional(),
})

// The sandbox has no storage access. Keep private text on a dedicated
// channel to this tab, outside the prompt, snapshot and save protocols.
let tab,
  sequence = 0
export async function recover(workspace) {
  const token = new URLSearchParams(location.search).get('artifact_load_token')
  if (!token || parent === window) return
  return new Promise((done) => {
    const { port1, port2 } = new MessageChannel()
    const timeout = setTimeout(() => {
      port1.close()
      done()
    }, 1200)
    port1.onmessage = ({ data }) => {
      clearTimeout(timeout)
      tab = port1
      let saved
      try {
        if (data) saved = entry.parse(JSON.parse(data))
      } catch {}
      done(saved?.workspace === workspace && Date.now() - saved.at < 12 * 60 * 60 * 1000 ? saved : undefined)
    }
    parent.postMessage({ type: 'workshop-tab', workspace, artifact_load_token: token }, location.origin, [port2])
  })
}

export function restoreInterview(saved, interview, key) {
  if (!interview || interview.key !== key) return saved
  const model = structuredClone(saved)
  for (const edit of interview.edits) {
    const q = model.questions.find((item) => item.id === edit.id)
    if (!q || (edit.answer === -1 ? edit.other === undefined : !q.options[edit.answer])) return saved
    Object.assign(q, edit)
    if (edit.answer !== -1) delete q.other
  }
  return model
}

export function keepInTab(workspace, draft, grill, warn, interview) {
  if (!tab) return warn(!!(draft || grill || interview))
  const id = ++sequence
  const timer = setTimeout(() => warn(!!(draft || grill || interview)), 1200)
  tab.onmessage = ({ data }) => {
    if (data.id !== id) return
    clearTimeout(timer)
    warn(!data.ok && !!(draft || grill || interview))
  }
  const value = draft || grill || interview ? { workspace, at: Date.now(), draft, grill, interview } : null
  tab.postMessage({ id, value })
  return () => clearTimeout(timer)
}
