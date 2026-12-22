# Keep Checkout open across local repositories

Run the commands from the project root with Python 3.12 or later, Git, ripgrep, and Bun on your path.
Choose a local workspace that contains only repositories and deployment files you approve for scanning.
The view includes local paths, revisions, and service details. Keep it private.

## Start a session

1. Replace `/path/to/workspace` with your workspace. Choose a new directory outside it for each session.

   ```sh
   python3 tools/product_view.py /path/to/workspace --watch "$HOME/checkout-session"
   ```

   Leave this terminal open. The watcher atomically replaces `view.json` in the new directory after each scan.
   It waits one second, then scans the selected workspace again using the pilot's file filters.
   It discovers new repositories and compares their Git identities, revisions, and dirty states.
   It compares content digests of scanned Python, TypeScript, and Compose files to detect additions, edits, deletions, and exact restores between scans.
   The watcher runs without hooks or network access.

2. Open a second terminal at the project root.

   ```sh
   python3 tools/product_view.py --follow "$HOME/checkout-session"
   ```

   In a terminal, changes since the previous scan appear below the inventory, followed by the freshness and coverage summary.
   The change list is replaced on each refresh.
   Follow the source links to check the route and event subscription.
   A supported link has Compose evidence. A candidate needs more evidence.
   Neither proves that a request ran. The service inventory also includes unrelated repositories.

3. To save a Markdown copy, run the next command in another terminal.

   ```sh
   python3 tools/product_view.py --show "$HOME/checkout-session"
   ```

   Redirect the output to a new file of your choice. Check its UTC expiry before using it.
   The copy stays fixed. The live reader checks for updates every quarter second.

## Check freshness and stop

The **As of** time records when the saved scan started. **Last success** records when the last current scan finished.
A **partial** or **failed** scan leaves the last success time unchanged. The display shows `none` if no current scan has finished.
For a partial scan, check the unresolved entries for
unavailable repositories, unsupported or unreadable files, Compose overrides, unresolved
builds or network modes, and ambiguous configured copies.
A **current** scan can still have unresolved calls or missing, ambiguous, or disjoint links.
If the refresh reports `Workspace unavailable`, restore workspace access. If it reports `Cannot run ripgrep executable rg`, make `rg` available on the watcher's path.
The watcher retries, and the failed snapshot has no links or change list.
Use a watcher session for `--show` and `--follow`. Both reject snapshots with missing or invalid timestamps, including single-scan JSON.
If the saved snapshot is unavailable or rejected, `--follow` displays `Checkout snapshot unavailable` and keeps checking. `--show` exits with an error.
A `No longer visible` message may indicate a temporarily unavailable repository. After a workspace outage, the reader
shows changes since the last current or partial scan, if one was available.

Press Ctrl+C in the watcher terminal to stop refreshing.
The reader hides the links and shows **expired** 30 seconds after the last saved scan started.
This also happens if the watcher crashes or takes too long to finish.
Press Ctrl+C in the reader terminal to close the view.

For a single scan without a saved session, omit `--watch` and its directory.
Add `--json` to inspect endpoint revisions and file digests.
