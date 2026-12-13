---
description: anyharness per-role model choices
---
# One section per harness: `## claude-code`, `## codex`, `## grok`, `## fx`, `## hermes`, `## pi`.
# A role line holds one or more arms, comma delimited. `<model>@<effort>` runs on the session's own
# provider, `<provider>/<model>@<effort>` on another. `inherit-parent` is the session's own model and effort.
# A role with no line uses its section's `default:` line. With no `default:` line it is `inherit-parent`.

## claude-code
feature, refactoring: sonnet@medium
bug-fix: sonnet@high
perf-issue: sonnet@high
hillclimb: sonnet@high
judgment-and-prose: opus@xhigh
hardest-tasks: opus@xhigh
how-explorer: sonnet@medium
how-explainer: opus@xhigh
why-investigators: sonnet@medium
why-synthesizer: opus@xhigh
reflect-tooling: opus@high
reflect-judgment, reflect-divergent, reflect-synthesizer: opus@xhigh
arena-runners: fable@xhigh, opus@high, sonnet@high
arena-cross-judge-pool: fable@xhigh, opus@high, sonnet@high
swarm-workers: opus@high
architect-runners: fable@xhigh, opus@high, sonnet@high
interrogate-reviewers: fable@xhigh, opus@high, sonnet@high
trail-reviewer: opus@high
routine: sonnet@medium
pr-recap-reader: codex/gpt-6-sol@medium
default: inherit-parent

## codex
feature, refactoring: gpt-6-sol@high
bug-fix: gpt-6-sol@xhigh
perf-issue: gpt-6-sol@xhigh
hillclimb: gpt-6-sol@xhigh
judgment-and-prose: gpt-6-sol@max
hardest-tasks: gpt-6-sol@max
how-explorer: gpt-6-sol@high
how-explainer: gpt-6-sol@max
why-investigators: gpt-6-sol@high
why-synthesizer: gpt-6-sol@max
reflect-tooling: gpt-6-sol@xhigh
reflect-judgment, reflect-divergent, reflect-synthesizer: gpt-6-sol@max
arena-runners: gpt-6-sol@max, gpt-6-sol@xhigh, gpt-6-luna@xhigh
arena-cross-judge-pool: gpt-6-sol@max, gpt-6-sol@xhigh, gpt-6-luna@xhigh
swarm-workers: gpt-6-sol@xhigh
architect-runners: gpt-6-sol@max, gpt-6-sol@xhigh, gpt-6-luna@xhigh
interrogate-reviewers: gpt-6-sol@max, gpt-6-sol@xhigh, gpt-6-luna@xhigh
trail-reviewer: gpt-6-astra@high
routine: gpt-6-luna@medium
pr-recap-reader: claude/sonnet@medium
default: inherit-parent
