### Pause safely

**You own a clean stop. Leave a checkpoint a cold-start agent can resume from.** This is explicit only. On "keep going", "going to bed, keep going", or "don't stop", do not pause.

1. **Stopped.** Stop at a safe boundary. Finish the current atomic step or back out of it. Start nothing new, and cancel any nested subagents.
2. **Nothing irreversible.** Take no irreversible action to pause. No PR and no push unless you already had one out.
3. **Durable.** Make the work durable.
   - Leave working records and unrelated edits out. Commit the task changes as one clear `wip:` commit on the current branch so nothing is lost. If the tree is broken, say so in the commit body in one line.
   - If the commit fails, leave the changes in place.
   - Save recovery files only if the uncommitted changes may be lost or the next agent cannot access them. Keep them beside the resume note. From the repository root, select exact relative filenames, including both sides of renames. Leave out private records and unrelated edits. If they share a file with task edits, hold recovery for resolution. Skip empty lists.
     - For tracked changes including staged additions, unstaged edits and deletions, use `git --literal-pathspecs diff --binary HEAD -- <tracked-files> > <patch>`.
     - For untracked files, use `git --literal-pathspecs ls-files -z -o --exclude-standard -- <untracked-files> | tar -czf <tarball> --no-recursion --null -T -`.
   - For each recovery file created, inspect the patch contents and inventory (`git apply --stat <patch>`) and archive inventory (`tar -tzf <tarball>`) against the intended changes before listing their paths in the resume note. If a recovery command fails or the contents differ from the task scope, keep the checkout intact and report the gap instead of handing off an incomplete or mixed checkpoint. Hand off authorized [working records](../../anyharness/references/task-records.md) separately.
4. **Resume note written.** Write the resume note off-context.
   - If the commit failed, record the error, the path of the checkout where it failed (even if temporary) and the uncommitted task files. For example, `Commit failed in <checkout path>: <error>. Uncommitted task files: <paths>.`
   - Capture intent, what you were doing, progress and what's verified, current state, next steps, key files, and gotchas.
   - Record the role each delegate ran on.
   - Write `resume.md` in the task’s `.audit/<task-slug>/` in a checkout the next agent can still access after the pause. If none is available, use an authorized private directory.
   - Include the actual paths of any saved source and spec rows. If a show-me-your-work trail exists, point at it instead of duplicating it.

**Reply:** Print the full absolute path to `resume.md` so the operator can copy it from any checkout. A relative link won't work after a checkout disappears. State where you are in the loop, what's on disk versus still in your head (paths, no diff dumps), the commits you made and whether the tree is clean, and the first action on resume. This is a pause, not a final report.
