import assert from 'node:assert/strict'
import { execFileSync, spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import { replay } from './replay.mjs'
import { replayScoped } from './scoped.mjs'

const here = import.meta.dirname
const mise = (...args) => execFileSync('mise', args, { encoding: 'utf8' }).trim()
const jar = process.env.TLA2TOOLS || path.join(mise('where', 'http:tla2tools@1.7.4'), 'tla2tools.jar')
const java =
  process.env.JAVA || (process.env.TLA2TOOLS ? 'java' : mise('which', 'java', '--tool', 'java@temurin-25'))
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'workshop-tlc-'))

function check(name, fault = 'none', expected) {
  const cfg = fs.readFileSync(path.join(here, name + '.cfg'), 'utf8').replace('"none"', JSON.stringify(fault))
  fs.copyFileSync(path.join(here, name + '.tla'), path.join(dir, name + '.tla'))
  fs.writeFileSync(
    path.join(dir, name + '.cfg'),
    cfg + (expected && fault === 'none' ? 'INVARIANT ' + expected + '\n' : ''),
  )
  const run = spawnSync(
    java,
    ['-XX:+UseParallelGC', '-Xmx512m', '-cp', jar, 'tlc2.TLC', '-workers', '1', '-fp', '0', name],
    { cwd: dir, encoding: 'utf8', timeout: 120000 },
  )
  if (run.error) throw run.error
  const output = run.stdout + run.stderr
  if (!expected) {
    assert.equal(run.status, 0, output)
    assert.match(output, /Model checking completed. No error has been found/, output)
    const summary = output.match(/.*distinct states found, 0 states left on queue\./)
    assert.ok(summary, output)
    console.log(name, summary[0])
    return
  }
  assert.notEqual(run.status, 0, output)
  assert.equal(output.match(/Error: Invariant (\w+) is violated/)?.[1], expected, output)
  const steps = Array.from(output.matchAll(/^State \d+: <(\w+) line /gm), (m) => m[1])
  assert.ok(steps.length, output)
  console.log(expected, steps.join(' → '))
  return steps
}

try {
  for (const [name, mutants] of Object.entries({
    Round: { auto: "Intentional", explore: "Intentional", old: "Latest" },
    Workshop: {
      pick: 'FreshPick',
      retain: 'CurrentPacket',
      leak: 'CurrentPacket',
      lose: 'Dissent',
      reply: 'RequestIdentity',
      pending: 'ReviewOnly',
    },
    Scoped: {
      prompt: 'CurrentAnswers',
      shallow: 'CurrentAnswers',
      reset: 'KeepUnrelated',
      restore: 'CurrentAnswers',
      global: 'CurrentAnswers',
      ballot: 'CurrentBallots',
    },
    Exchange: {
      key: 'FreshKey',
      remote: 'Inspected',
      reuse: 'SingleUse',
      finish: 'VerifiedRevision',
      overwrite: 'SourcePreserved',
      drift: 'VerifiedSource',
      readback: 'VerifiedBody',
    },
    DirectSpec: { blind: 'AppliedOnMatch', assume: 'ReceiptVerified' },
    Readback: {
      stale: 'EvidenceCurrent',
      late: 'EvidenceCurrent',
      retain: 'CallerCurrent',
      replay: 'CallerCurrent',
      early: 'CallerCurrent',
      route: 'SameOwner',
    },
    Lifecycle: {
      renew: 'Accepted',
      route: 'OwnerPreserved',
      baseline: 'EvidenceFirst',
      gap: 'NoOpenGap',
      skip: 'Accepted',
      auto: 'MayBuild',
      push: 'MayPublish',
      land: 'MayMerge',
      delegate: 'BriefPreserved',
      later: 'BriefPreserved',
      vote: 'AwaitingConsent',
      reuse: 'MayBuild',
    },
  })) {
    check(name)
    for (const [fault, invariant] of Object.entries(mutants)) {
      const trace = check(name, fault, invariant)
      if (name === 'Workshop') await replay(trace)
      if (name === 'Scoped') replayScoped(trace)
    }
  }
  for (const prop of ['NoReconfirmedParent', 'NoScopedRecovery']) replayScoped(check('Scoped', 'none', prop))
  for (const prop of ['NoChatAgreement', 'NoPausedReturn', 'NoAdvisoryPoll', 'NoSecondMerge'])
    check('Lifecycle', 'none', prop)
  check('Round', 'none', 'NoEditedRound')
  check('Round', 'none', 'NoPartialRound')
  check('Readback', 'none', 'NoLateRecovery')
  for (const prop of ['NoRoundTrip', 'NoRecheck', 'NoRematch']) await replay(check('Workshop', 'none', prop))
} finally {
  fs.rmSync(dir, { recursive: true, force: true })
}
