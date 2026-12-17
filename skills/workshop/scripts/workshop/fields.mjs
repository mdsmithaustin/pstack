import { z } from 'zod/v4'

const question = z.string().regex(/^Q[1-9]\d*$/)
const text = z.string().trim().min(1).max(800)
export const sticky = z.strictObject({
  id: z.uuid(),
  question,
  text,
  group: z.string().trim().min(1).max(50),
  quote: text.optional(),
  source: z.enum(['Workshop', 'FigJam']),
  origin: z
    .string()
    .regex(/^https:\/\/www\.figma\.com\/board\/[a-zA-Z0-9]{22,128}\?node-id=\d+-\d+$/)
    .optional(),
  disposition: z.enum(['Idea', 'Objection', 'Question', 'Addressed']),
})
export const notebook = z
  .array(sticky)
  .max(120)
  .refine((rows) => new Set(rows.map((r) => r.id)).size === rows.length, 'Duplicate note ID')

const sentence = z.string().trim().max(800)
export const outcome = z.strictObject({
  question,
  topic: sentence.min(1),
  origin: z
    .string()
    .regex(
      /^https:\/\/www\.figma\.com\/(?:board|design|specs?|figspec)\/[a-zA-Z0-9]{22,128}(?:\?node-id=\d+-\d+)?$/,
    )
    .optional(),
  decision: sentence.min(1),
  reason: sentence,
  example: sentence,
  open: z.boolean(),
  replaces: z.uuid().optional(),
})
