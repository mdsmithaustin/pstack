Read this reference fully and apply before continuing your response.

A `$<name>`, `%<tool>` or `@<provider>:<agent-name>@<role>` token counts only in plain text. Inside a code span or a code block it is literal text, not a token.

When the sentence that holds a link, a `$<name>` token or a spawn token states a condition (`When ...`, `If ...`, `Only for ...`), first decide whether that condition is true for this invocation. If it is false, do not read the file, load the skill or start the spawn, and do not act on it. If it is true, treat the link or token like any other.

# Skill references

- Any token written as `$<name>` in this file or in skill outputs refers to a Skill.
- **Substitute inline:** replace each `$<name>` token, at every occurrence, with that skill's resolved output. Resolve the chain depth-first before writing the final response. Two tokens with the same name are two resolutions.
- **Get the instructions:** check whether that skill's instructions are already fully in this conversation, Reuse a copy only if its text is verbatim in the conversation now: a Skill tool result, a `<command-name>` block, or a Read that reached the end of the file. A summary or a mention (compaction can leave one) doesn't count, so load it again.
  - **Claude Code:** For a model-invocable skill, call the Skill tool with `skill: "<name>"`.  For any other skill, including those disable-model-invocation, Read `../<name>/SKILL.md`, relative to the invoking skill's base directory.
  - **Read the whole skill file** with no offset or limit, and keep reading until the end of the file.
- **Apply instructions every time:** whether the text was just loaded or was already in context, execute every instruction in it as new work for this invocation An earlier copy describes what to do. It doesn't mean the work is done. Actions from a previous invocation (subagents, tool calls, lookups) don't count. Run them again and use fresh results.
- **Follow the chain:** if the skill contains further `$<name>` tokens or include links, resolve them the same way.

# Include references

A markdown link, such as `[file.md](file.md)`, is an include directive, not documentation.

- Check whether the file text is fully in this conversation, Reuse a copy only if its text is verbatim in the conversation now: a Read that reached the end of the file. A summary or a mention (compaction can leave one) doesn't count, so Read it again, with no offset or limit, and keep reading until the end of the file.
- Then execute every instruction in it as new work for this invocation. Earlier copies describe what to do; they don't mean the work is done. Actions from a previous invocation (subagents, tool calls, lookups) don't count. Run them again and use fresh results.

# Tools

- Any token written as `%<tool>` in this file or in skill outputs refers to a tool below. Use your session's own tool for it, whatever it is called. Check your deferred tools before you decide you have none.
- `%worklist` is an ordered list of items, each `pending`, `in progress`, `completed` or `skipped: <reason>`, with at most one in progress. Keep it in your session's task, todo or plan tool, and update it each time an item changes state. With no such tool, post it in your reply as a numbered list, and post it again when an item changes.
- `%loop` is a prompt your session runs again on an interval or when an event wakes it. Use your session's loop, schedule or wake-up tool. With no such tool, say so in your reply and give the time of the next run.
- `%ask` is a question only the user can answer. Use your session's question tool, one question per decision, with the answer you recommend first. With no such tool, ask in your reply and end your turn.

# Spawn Agents, SubAgents and Delegation

- Any token written as `@<agent-name>@<role>` in this file or in skill outputs refers to a SubAgent delegation spawn. The role decides the model, and the role's definition decides the provider.
- A token may pin the provider as `@<provider>:<agent-name>@<role>`. A pinned provider replaces the one in the role's definition.
- A provider is a model provider: `claude`, `codex`, `grok`, or a custom connection by its configured name. A harness that connects to several providers, such as fx, hermes or pi, is never a provider.

**Steps:**

## 1. Access role Configuration

1. Locate the user and project map
   - **User** Check the user's home `.agents` directory (`~/.agents` on macOS/Linux, `%USERPROFILE%\.agents` on Windows) for `anyharness-models.md`.
   - **Project** Project root `.agents/anyharness-models.md`
2. **Permission check:** If your environment restricts reading files outside the current project directory, or requires approval to run a shell command to access it:
   - Stop and ask the user for permission before proceeding.
   - State the exact file path you need to read and why it is needed for this task.
3. Check whether the located files text are fully in this conversation, Reuse a copy only if its text is verbatim in the conversation now: a Read that reached the end of the file. A summary or a mention (compaction can leave one) doesn't count, so Read it again, with no offset or limit, and keep reading until the end of the file.
4. **Fallback:** If the user declines or your harness cannot access paths outside the workspace, ask them to either paste the relevant contents directly or copy the file into the project's local `.agents/` directory.

## 2. Identify model and provider

Using Project and then User anyharness-models in that order, find the section for the harness you are running in (`## claude-code`, `## codex`, `## grok`, `## fx`, `## hermes`, `## pi`) and the matching <role>: line in it. When the file has no section for your harness, use the lines above the first section, which are written for the `claude` provider.

The line holds one or more definitions, comma delimited. Each is a separate subagent `arm`, written `<model>@<effort>` or `<provider>/<model>@<effort>`. A definition without `<provider>/` runs on the provider your session is already on. The text before the first slash is always the provider, so a model whose own name contains a slash must be written with its provider in front, such as `gateway/openai/gpt-6-astra@high`.

When neither file has a line for the role, use the `default:` line the same way. A definition of `inherit-parent` means your session's own provider, model and effort.

## 3. Spawn procedure

To spawn a defined `arm` use its <provider>, <model> and <effort> with the first matching mechanism:

1. The arm names no provider, or names the one your session is already on → your harness's native subagent or delegation tool, whatever it is called. One invocation per arm, concurrently in background where possible.
   - Pass the arm's model and effort in the call.
   - Codex: always set `fork_turns` to `"none"`, or the child copies your conversation and ignores the model and effort.
   - Grok: its tool takes neither. For your session's own model pass the agent type `anyharness-<effort>`, and for any other run the `grok` command under **Subprocess lines**.
   - Hermes: pass the arm exactly as written, such as `codex/gpt-6.2-sol@high`, as `option` on that task in `delegate_task`.
2. Your harness connects to several providers (fx, hermes, pi) and has this one configured → stay in your harness and pass <provider> as the model provider: its native delegation tool when that takes a provider, otherwise its own command under **Subprocess lines**.
3. <provider> matches a CLI on this machine (`claude`, `codex`, `grok`) → run that CLI as a subprocess with its command under **Subprocess lines**.
4. No subprocesses either → run the arms sequentially inline, one at a time, each writing its report to a file before the next starts, then synthesize. A verdict or review that runs inline is not independent. Label it `self-review` in the verdict and in the reply.

When the arm's provider is neither configured in your harness nor a CLI on this machine, do not substitute another model. Say which provider the role needs and that this harness cannot reach it.

**Subprocess lines.** Run one invocation per arm, concurrently in background shells. Put the whole brief in the `PROMPT` variable, keep `< /dev/null`, and collect each arm's report from stdout. Leave out a bracketed part that does not apply: an <agent-name> of `default` means no `--agent`.

```sh
# claude
claude -p "$PROMPT" --model <model> --effort <effort> --permission-mode bypassPermissions [--agent <agent-name>] < /dev/null
# codex
codex exec --skip-git-repo-check -m <model> -c model_reasoning_effort=<effort> -s workspace-write "$PROMPT" < /dev/null
# grok
grok -p "$PROMPT" -m <model> --effort <effort> --always-approve [--agent <agent-name>] < /dev/null
# fx, for any provider it connects to
fx ask --provider <provider> --model <model> --effort <effort> --auto --no-save -- "$PROMPT" < /dev/null
# pi, for any provider it connects to
pi -p --no-session --provider <provider> --model <model> [--thinking <effort>] "$PROMPT" < /dev/null
# hermes, for any provider it connects to
hermes -z "$PROMPT" --provider <provider> -m <model> --reasoning <effort> --yolo < /dev/null
```
