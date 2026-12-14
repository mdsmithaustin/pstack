### Authoring or modifying a skill

**You own the skill's voice.**

When in doubt, delete. Keep only prose that changes a decision. Match tone to scope. Point at structural sources (types, READMEs, config), per $principle-encode-lessons-in-structure.
- **State the rule, and its reason where the mechanism can differ.** Tell the agent to do the thing. When the rule names a tool, a parameter, or how one harness behaves, add the reason in one clause, because the reason lets an agent on another harness find the equivalent action. Skip the reason when the rule is plain without one.
- **Name the intent, not one harness's parameter.** Write "run it in the background" or "start it with a fresh context". Keep exact tool names and parameters in one place per harness, so a step reads the same on every CLI.
- **Give each case its own line.** When a step or paragraph covers several cases, write one list item per case and open it with its condition. Keep every line to at most 150 words, because a reader that skims a long block keeps its start and end and loses the middle.
- **Open each step with its outcome.** State the condition that makes the step done before the actions, so the agent can tell done from not done.
- **Delegate by name.** To delegate to another skill, write the target skill's name after a dollar sign in plain text, never in code font, in the sentence that says what to do with it. For the how skill, that is a dollar sign followed by how. Don't restate its content.
- A workflow you keep hitting but isn't captured → propose a new skill.

1. **Authored.** Author the `SKILL.md` per the [agentskills.io](https://agentskills.io) format: YAML frontmatter with `name` (kebab-case, matching the directory) and a `description` that names the concrete triggers — the words a user or task would actually contain — not generic keywords; then a body that opens with when-to-use, keeps steps imperative, and pushes bulk detail into `references/` files read on demand. Place project skills in `.agents/skills/<name>/`, personal ones in `~/.agents/skills/<name>/`, then link each project skill into whatever directories the CLIs in use discover skills from (what `npx skills` maintains on install) so every CLI finds it.
   Write each step for an agent to execute. Use $technical-writing, then follow its STE layer.
2. **Validated.** Validate the skill: frontmatter has `name` and `description`, referenced files exist, cross-skill links resolve, and no line runs past 150 words. Where the repository has its own skill checks, run them here.
3. **Tested.** Test cases if structural. When the change is meant to alter how agents behave, run [Eval](eval.md). Otherwise skip subjective cases.
4. **Published.** When the endpoint is a pushed branch, a reviewable PR or merge, run [Opening a PR](opening-a-pr.md).

**Reply:** summary of the skill, key design decisions, validation notes.
