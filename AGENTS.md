# Developing PStack

Agent instructions are source code. Skills, playbooks, agent definitions, prompts
and instruction-bearing references define executable behavior, even in Markdown.

Review changes for unintended behavior and verify affected decisions in proportion
to the risk. Classify commits and PRs by their effect. Use `feat` for new behavior,
`fix` for corrections and `refactor` for restructuring that preserves behavior.
Reserve `docs` for changes that only inform human readers.

Keep task briefs, plans, research notes and reviews in ignored
`.audit/<task-slug>/`. Pass the relevant revision to the next owner privately.
Check staged changes and the whole PR for working records. Maintain the
instructions, tests and documentation readers need after delivery.
