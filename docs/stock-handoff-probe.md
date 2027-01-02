# Test stock no-mistakes handoff compatibility

Use this developer probe to check whether removing the stock Git remote leaves the old gate active.
It compiles the pinned stock source without patches and compiles the current managed engine
from the same source with the PStack patch. It uses fresh build caches.

Use Python 3.14 or later, Go 1.27.5, Git, curl, Docker with Linux amd64 support, and a local
copy of the upstream source archive. The probe downloads the patch from PStack Builds
and checks both inputs against the [Gatekeeper contract](../skills/poteto-mode/scripts/no-mistakes/gatekeeper.json).
The build may download Go modules from the public Go module proxy. Prepare the
container image beforehand.

```sh
docker pull --platform linux/amd64 python:3.12-bookworm
python3 -IB tools/check_stock_handoff.py --archive /path/to/pinned-source.tar.gz
```

The container runs with networking disabled and with a read-only mount containing
the probe, wrapper and build outputs. The probe runs wrapper commands through the
[source build launcher](../tools/source_build.py), so lifecycle commands install the managed
engine it compiled under its own source build key, not the published Linux release.
It creates private homes and local Git
remotes. It does not use the installed stock executable, its daemon, or live
model credentials. A local agent executable fails if invoked during the admission checks.
For each completed admission-only push, the probe matches the newest run to the submitted repository,
branch and head and checks that every pipeline step was recorded as skipped.
The stock `rerun` check verifies admission and retention of the previous run.

The probe exercises linked worktrees and repositories starting with either
gate. The `ROUTING` line confirms that the linked worktree shares the first
managed gate while a separate clone of the same origin stays off.
The probe verifies that managed activation recognizes and refuses an upstream
registration without changing its fetch or push URL. It then deliberately removes
the stock remote in both handoff fixtures and checks whether the old stock
gate can still accept pushes and create runs. It checks that stock can reclaim
its registration and retain the original task run, the admitted rerun, and the
completed linked-worktree run. The same unrelated stock repository must complete
a distinct all-skipped run for a new branch and commit at each checkpoint,
midway and after the managed-first fixture. The probe verifies the new gate ref
matches the submitted head. Its original fetch and push URLs and the recorded
stock daemon PID must match before and after each run.
It also checks that the retained managed binary and hook refuse requests after
stock takes over.

Look for five `ATTEMPT` JSON records. In the first four, the upstream gate (`stock`) accepts a
rerun and two pushes to stale gate paths. The retained PStack Gatekeeper
hook (`managed`) refuses a push. Each record includes the pinned revision,
the upstream daemon's PID and start time, the admission result, and the run
ID or `null` on refusal.

Compare `refs_before` and `refs_after` for the disposable origin.
`changed_refs` lists differences between snapshots. The snapshots can miss
temporary changes and cannot identify the writer or prove publication or
exclusion. The first four records mark downstream `push` and `pr` as `untested`.

The fifth attempt enables publication on the stale stock path. The pin requires
Review before Push. For this case a local executable returns a simulated review
of `fixture.txt` with no findings. The probe supplies the PR title and body.
The stock engine runs Review, Push and PR. The other six steps must stay skipped.
The probe restores the failing agent executable before the unrelated repository's
final admission check.

A local SSH double routes Git to the disposable bare origin. A local `gh`
double accepts PR creation and serves the saved body and head for readback.
The GitHub URLs in the log identify fixture data. No request leaves Docker.

- `WRITE_CONTROL` records the probe's own push and PR on `control`.
- `stale-push-simulated-review` must report `observed` for both writes on
  `publish`. The probe matches the committed Git transaction in `ref_events`,
  the origin ref and the PR head to the submitted commit. The PR double reads
  the head from the origin and saves the PR separately for each branch.

On Linux amd64 with the previously pinned stock revision `91d52d7b96068808cfc2f49c872b81957028a3fc`,
the stock CLI refuses to initialize over another home's remote. Its `rerun` and
old bare repository can still start runs after the managed gate takes over.
The old hook can also publish to both local services with simulated review.
Removing only the Git remote leaves the old gate active. Other upstream revisions and targets
remain untested. The publication case covers a new branch and PR creation.
Live provider behavior, PR updates, competing writes during handoff, and the
exclusion of autonomous daemon jobs remain unverified. Queued retries and
daemon restarts are also untested.
The [attended switch](./integration-build.md#switch-gates) retires the old registration
before activating its replacement. This probe tests remote removal alone.

Exit 1 with `RESULT blocked` means the probe reproduced the incompatibility.
Exit 2 means the experiment was incomplete, including when the observed behavior
changed. The probe does not certify a safe migration, and its fixture operations
must not be applied to an enrolled repository.
