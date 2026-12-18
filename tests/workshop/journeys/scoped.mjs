import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import path from 'node:path'

const tool = path.resolve(import.meta.dirname, '../../../skills/workshop/scripts/workshop.mjs')
const build = execFileSync(process.execPath, [tool, 'prepare'], { encoding: 'utf8' }).trim()
const { check, apply } = await import(build + '/patches.mjs')
const { nextBrief, finalBrief } = await import(build + '/brief.mjs')
const { sections } = await import(build + '/sections.mjs')
const { interviewInput } = await import(build + '/grilling.mjs')
const { pollCommand, stale } = await import(build + '/polls.mjs')
const { ready } = await import(build + '/model.mjs')

export function replayScoped(steps) {
  let access = false, display = false, visitors = false
  const text = () => '## Access\n' + (access ? 'Public' : 'Private') + '\n## Display\n' + (display ? 'Small' : 'Large')
  const [a, b] = sections(text())
  const prompt = () => visitors ? 'Can visitors refresh?' : 'Can staff refresh?'
  const question = (id, prompt, section, when) => ({
    id, prompt, section, when, recommendation: 'Yes', options: ['Yes', 'No'], picked: true, answer: 0, why: 'Changes refresh behavior.',
  })
  const base = check({ title: 'Refresh', questions: [
    question('Q1', prompt(), a.id),
    question('Q2', 'Every minute?', b.id, 'Q1=0'),
    question('Q3', 'Show countdown?', b.id, 'Q2=0'),
    question('Q4', 'Show timestamps?', b.id),
    question('Q5', 'Keep this layout?'),
  ] })
  const state = { n: 1, base, brief: text(), reviewers: ['Editor'] }
  const all = base.questions.map(q => q.id)
  for (const question of all) pollCommand(state, base, { action: 'start', question })
  const ballots = new Set(all)
  let expected = new Set(all)
  function verify(step) {
    const ids = all.filter(id => expected.has(id))
    for (const poll of state.polls) {
      if (!expected.has(poll.card.id)) ballots.delete(poll.card.id)
      if (stale(poll, state.base)) poll.stale = true
      assert.equal(!poll.stale, ballots.has(poll.card.id), step + ' ballot ' + poll.card.id)
    }
    assert.deepEqual(state.base.questions.filter(q => q.picked).map(q => q.id), ids, step + ' stored')
    assert.deepEqual(interviewInput(state.base).picks.map(p => p.id), ids, step + ' listener')
    assert.deepEqual([...finalBrief(state).matchAll(/^### (Q\d+) · /gm)].map(m => m[1]), ids, step + ' handoff')
  }
  verify('Initial')
  for (const step of steps) {
    switch (step) {
      case 'EditAccess':
        access = !access
        nextBrief(state, { brief: text(), notes: [] })
        for (const id of ['Q1', 'Q2', 'Q3', 'Q5']) expected.delete(id)
        break
      case 'EditDisplay':
        display = !display
        nextBrief(state, { brief: text(), notes: [] })
        for (const id of ['Q2', 'Q3', 'Q4', 'Q5']) expected.delete(id)
        break
      case 'Reframe':
        visitors = !visitors
        state.base = apply(state.base, [['/questions/0/prompt', prompt()]])
        for (const id of ['Q1', 'Q2', 'Q3']) expected.delete(id)
        break
      case 'ConfirmAccess':
        state.base.questions[0].picked = true
        expected.add('Q1')
        break
      case 'ConfirmAll':
        for (const q of state.base.questions) {
          assert.ok(ready(state.base).includes(q))
          q.picked = true
        }
        expected = new Set(all)
        break
      default: throw Error('Unhandled action ' + step)
    }
    verify(step)
  }
  console.log('Scoped replay passed', steps.join(' → '))
  return {
    picks: state.base.questions.filter((q) => q.picked).map((q) => q.id),
    ballots: state.polls.filter((poll) => !poll.stale).map((poll) => poll.card.id),
  }
}
