import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { test } from 'node:test'

const launcher = path.resolve(import.meta.dirname, '../../../skills/workshop/scripts/workshop.mjs')
const build = execFileSync(process.execPath, [launcher, 'prepare'], { encoding: 'utf8' }).trim()
const { run } = await import(build + '/session.mjs')

test('two reviewers, Alignment and caller acknowledge one exact return without granting authority', async (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-receipts-'))
  const dir = root + '/test'
  const file = root + '/input.json'
  const session = (cmd, arg) => run(cmd, dir, arg)
  const input = JSON.parse(fs.readFileSync(import.meta.dirname + '/../press.json'))
  input.reviewers = ['Support', 'Press', 'Buyer']
  input.context.caller = { item: 'Print order', playbook: 'Feature' }
  fs.writeFileSync(file, JSON.stringify(input))
  const { key } = await session('open', file)
  t.after(async () => {
    try {
      await session('close')
    } finally {
      fs.rmSync(root, { recursive: true, force: true })
    }
  })
  const read = (name) => fs.readFileSync(dir + '/' + name, 'utf8')
  await session('writeBrief', { key, action: 'poteto' })
  const packet = read('poteto.md')
  const { digest, caller } = await session('watch', 1)
  assert.equal(caller.playbook, 'Feature')
  assert.equal(digest, createHash('sha256').update(read('brief.md')).digest('hex'))
  const ack = async (role, by, extra = {}) => {
    const evidence = role === 'reviewer' ? undefined : (await session('watch', 1)).evidence
    fs.writeFileSync(
      file,
      JSON.stringify({
        key,
        digest,
        role,
        by,
        evidence,
        readback: 'A denied claim reserves nothing.',
        ...extra,
      }),
    )
    return session('ack', file)
  }
  await assert.rejects(ack('reviewer', 'Unknown'), /Unknown workshop reviewer/)
  await assert.rejects(ack('reviewer', 'Press', { digest: 'a'.repeat(64) }), /Stale/)
  await assert.rejects(ack('caller', 'Feature'), /only after Alignment/)
  await assert.rejects(ack('alignment', 'Alignment', { accepted: true }), /accepted/)
  await ack('reviewer', 'Support', { concerns: 'What if the slot is gone?' })
  await ack('reviewer', 'Press')
  assert.equal((await ack('reviewer', 'Press')).acknowledgments.length, 2)
  await assert.rejects(ack('reviewer', 'Press', { readback: 'Overridden' }), /Already acknowledged/)
  fs.writeFileSync(dir + '/poteto.md', packet + 'Extra')
  await assert.rejects(session('watch', 1), /handoff changed/)
  await assert.rejects(ack('reviewer', 'Buyer'), /altered/)
  fs.writeFileSync(dir + '/poteto.md', packet)
  await assert.rejects(ack('alignment', 'Alignment', { evidence: '0'.repeat(64) }), /readbacks changed/)
  await ack('alignment', 'Alignment')
  await assert.rejects(ack('caller', 'Research'), /original caller/)
  await ack('caller', 'Feature')
  const receipt = await session('watch', 1)
  assert.equal(receipt.acknowledgments.length, 4)
  assert.equal(receipt.acknowledgments[0].concerns, 'What if the slot is gone?')
  await ack('reviewer', 'Buyer', { concerns: 'Do I lose the deposit?' })
  const late = await session('watch', 1)
  assert.equal(late.acknowledgments.filter((a) => a.superseded).length, 2)
  await assert.rejects(ack('caller', 'Feature'), /only after Alignment/)
  await ack('alignment', 'Alignment')
  await ack('caller', 'Feature')
  assert.equal(read('poteto.md'), packet)
  assert.equal(JSON.parse(read('state.json')).context.acceptedRevision, undefined)
  await session('writeBrief', {
    action: 'focus',
    key,
    finding: {
      question: 'Q1',
      topic: 'No slot',
      decision: 'Does the job queue?',
      open: true,
      reason: '',
      example: '',
    },
  })
  assert.deepEqual((await session('status')).acknowledgments, [])
  assert.equal(fs.existsSync(dir + '/poteto.md'), false)
  await session('writeBrief', { key: (await session('status')).key, action: 'poteto' })
  await assert.rejects(ack('caller', 'Feature'), /Stale/)
  assert.deepEqual((await session('watch', 1)).acknowledgments, [])
})

test('a question-free return preserves the original request, open work and delegated scope', async (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-open-return-'))
  const dir = root + '/session'
  const file = root + '/input.json'
  const session = (cmd, arg) => run(cmd, dir, arg)
  const brief = 'Find connections between things I read.'
  const context = {
    caller: { item: 'Reading tool', playbook: 'Figure It Out' },
    goal: brief,
    decisions: ['Keep notes local.'],
    delegated: ['Choose the card layout.'],
    openQuestions: ['Which connections should resurface?'],
    endpoint: 'Review the brief only.',
    acceptedRevision: 'R0',
  }
  fs.writeFileSync(file, JSON.stringify({ brief, context }))
  const first = await session('open', file)
  t.after(async () => {
    try {
      await session('close')
    } finally {
      fs.rmSync(root, { recursive: true, force: true })
    }
  })
  const revised = brief + '\n\nExample only: compare two oak leaves.'
  await session('writeBrief', { action: 'save', key: first.key, brief: revised, notes: [] })
  const { key } = await session('status')
  await assert.rejects(session('writeBrief', { action: 'poteto', key: first.key }), /draft changed/)
  await session('writeBrief', { action: 'poteto', key })
  const event = await session('watch', 1)
  assert.equal(event.event, 'alignment')
  assert.deepEqual(event.caller, context.caller)
  const state = JSON.parse(fs.readFileSync(dir + '/state.json'))
  assert.equal(state.originalBrief, brief)
  assert.deepEqual(state.base.questions, [])
  const packet = fs.readFileSync(event.path, 'utf8')
  assert.ok(packet.includes(revised))
  assert.ok(packet.includes('Goal · ' + brief))
  assert.ok(packet.includes('Stop at · ' + context.endpoint))
  for (const [label, entries] of [
    ['Prior decisions', context.decisions],
    ['Delegated choices', context.delegated],
    ['Open questions', context.openQuestions],
  ]) {
    const section = packet.split('## ' + label + '\n')[1]?.split('\n## ')[0]
    assert.ok(section?.includes(entries[0]), label)
    for (const other of [context.decisions, context.delegated, context.openQuestions])
      if (other !== entries) assert.ok(!section.includes(other[0]), label)
  }
  assert.match(packet, /Previously accepted · R0 \(earlier revision only\)/)
  assert.match(packet, /Revision acceptance and implementation authorization are both outstanding/)
  assert.doesNotMatch(packet, /## Answers kept for review/)
})
