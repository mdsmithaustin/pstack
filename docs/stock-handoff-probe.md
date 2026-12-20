# Test stock no-mistakes handoff compatibility

Run this developer probe before implementing repository migration for a new upstream pin.
It compiles the pinned stock source without patches and compiles the current managed engine
from the same source with the PStack patch. It uses fresh build caches.

Use Python 3.12 or later, Go 1.25.0, Git, Docker with Linux amd64 support, and a local
copy of the upstream source archive. The probe checks the archive against the
[wrapper's pin and digest](../skills/poteto-mode/scripts/no-mistakes.py).
The build may download Go modules from the public Go module proxy. Prepare the
container image beforehand.

```sh
docker pull --platform linux/amd64 python:3.12-bookworm
python3 -IB tools/check_stock_handoff.py --archive /path/to/pinned-source.tar.gz
```

The container runs with networking disabled and with a read-only mount containing
only the probe and its build outputs. It creates private homes and local Git
remotes. It does not use the installed stock executable, its daemon, or live
model credentials. A local agent executable fails if invoked. Receipt-only runs
skip all validation and publication steps in the fixtures.

The probe deliberately changes one disposable checkout's remote to test whether
stock authority survives a remote change. It exercises linked worktrees, two
stock repositories on one daemon, and a repository that starts with the managed
gate. It checks whether the original stock registration can create runs and
accept pushes through its old gate path, and whether stock can reclaim its
registration with history intact.

On the pinned revision `91d52d7b96068808cfc2f49c872b81957028a3fc`, the stock CLI
refuses to initialize over another home's remote. However, its `rerun` and old
bare repository can still start runs after the managed gate takes over.
A reversible repository-specific stock retirement capability is required before
Gatekeeper can advertise repository migration.

Exit 1 with `RESULT blocked` means the probe reproduced the incompatibility.
Exit 2 means the experiment was incomplete, including when the observed behavior
changed. The probe does not certify a safe migration, and its fixture operations
must not be applied to an enrolled repository.
