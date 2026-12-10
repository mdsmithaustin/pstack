# Transcripts

Read only this workspace's sessions. Other projects' transcripts are private. Confirm the location below through the live session or CLI help before you read.

- **Claude Code.** `~/.claude/projects/<slug>/<session-id>.jsonl`, with subagents under `<session-id>/subagents/`. The slug is the workspace path with every character other than a letter or digit replaced by `-`.
- **Codex.** `$CODEX_HOME/sessions/<year>/<month>/<day>/rollout-*.jsonl`, with `CODEX_HOME` defaulting to `~/.codex`. Older rollouts end in `.jsonl.zst`. `session_meta.payload.cwd` names the workspace.
- **Grok Build.** `~/.grok/sessions/<url-encoded cwd>/<session>/`, with each spawn under `subagents/<id>/`.
- **Hermes.** A SQLite store. `hermes sessions list --all` lists sessions and `hermes sessions` exports one.
- **Any other harness.** Inspect its CLI help or documented data directory.
