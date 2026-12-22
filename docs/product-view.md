# Keep Checkout open across local repositories

Run the commands from the project root with Python 3.14.7, Git, ripgrep, and Bun on your path.
Choose a local workspace that contains only repositories and deployment files you approve for scanning.
The view includes local paths, revisions, and service details. Keep it private.

## Start a session

1. Replace `/path/to/workspace` with your workspace. Choose a new directory outside it for each session.

   ```sh
   python3 tools/product_view.py /path/to/workspace --watch "$HOME/checkout-session"
   ```

   Leave this terminal open. The watcher saves `view.json` in the new directory.
   It waits one second after each scan, then checks the entire workspace again.
   It picks up new Git repositories, commits, and uncommitted edits without hooks or network access.

2. Open a second terminal at the project root.

   ```sh
   python3 tools/product_view.py --follow "$HOME/checkout-session"
   ```

   In a terminal, look below the inventory for scan times and changes since the previous scan.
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

A **partial** scan leaves the last success time unchanged. Check the unresolved entries for
unavailable repositories, unsupported or unreadable files, Compose overrides, unresolved
builds or network modes, and ambiguous configured copies.
A **current** scan can still have unresolved calls or missing, ambiguous, or disjoint links.
If the refresh **failed**, restore access to the workspace. The watcher retries.
A missing repository in either case may still exist. After a workspace outage, the reader
shows changes since the last current or partial scan, if one was available.

Press Ctrl+C in the watcher terminal to stop refreshing.
The reader hides the links and shows **expired** 30 seconds after the last scan started.
This also happens if the watcher crashes or takes too long to finish.
Press Ctrl+C in the reader terminal to close the view.

For a single scan without a saved session, omit `--watch` and its directory.
Add `--json` to inspect endpoint revisions and file digests.
