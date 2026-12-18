// A passage or design source can be reviewed before a decision exists.
export const subjects = (m) => [...(m?.questions || []), ...(m?.sources || [])]
export function subject(m, id) {
  if (id === 'Brief') return { id, prompt: m.title }
  return subjects(m).find((s) => s.id === id)
}
