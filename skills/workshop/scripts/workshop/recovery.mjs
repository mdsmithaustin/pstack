import { z } from 'zod/v4'
import { BRIEF_LIMIT, outcome, sticky } from './fields.mjs'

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
  value: outcome.extend({ topic: z.string().max(BRIEF_LIMIT), decision: field, example: field, reason: field }),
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
    parent.postMessage({ type: 'workshop-tab', artifact_load_token: token }, location.origin, [port2])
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
