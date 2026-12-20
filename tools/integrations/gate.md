# Rebuild PStack Gatekeeper from local inputs

Use this pilot recipe from the PStack checkout on Linux amd64 or macOS arm64.
Put Python 3.12 or later, Git and exactly Go 1.25.0 on `PATH`.
Online collection also needs curl.
Use a new directory for each output. Its parent must exist. Keep the build
output outside the input directory.

## Collect while online

```sh
work=$(mktemp -d)
python3 -IB tools/integrations/gate.py collect --output "$work/inputs"
```

Collection uses curl for the pinned source and the public Go proxy for modules.
It checks the archive digest and uses Go to verify modules against the archived
`go.sum`. A checksum error or a change to either module file stops collection.

Keep the complete input directory, the matching PStack checkout and the
toolchain together. Protect `inventory.json` with the rest of your trusted
recovery media. Its hashes detect file changes. They cannot authenticate a
replacement inventory.

## Build offline

Disconnect external networking. Allow local sockets for the wrapper tests.
Set `work` to the directory that contains the restored `inputs` if you changed hosts.

```sh
python3 -IB tools/integrations/gate.py build --inputs "$work/inputs" --output "$work/engine"
```

A nonzero exit from either command means the operation failed.
The build checks the inventory and uses fresh caches, the local file proxy
and the native target with CGO disabled. The wrapper applies the patch and
requires a passing `TestPstack` test in each of eight packages before compilation.
Look for `pstack-gatekeeper`, `LICENSE` and the legacy IPC identifier in
`build-id` under `engine`. This command leaves the installed cache and repository
registration alone. It does not qualify a release.

## Test with retained archives

Export `PSTACK_GATE_MEDIA` with the path to a directory containing
`no-mistakes.tar.gz` and `modules.tar.gz`. To create these from a collection,
copy `inputs/no-mistakes.tar.gz` and archive the contents of `inputs/proxy`
at the root of `modules.tar.gz`.
The tests unpack a copy and use `collect --archive FILE --proxy DIRECTORY`
to replace both online sources. Supply both options together or omit both.

```sh
python3 -m unittest discover -s tools -p test_offline_gate.py -v
```

The rehearsal activates a copy of the rebuilt binary in a disposable Git
repository with a private cache. It verifies a complete inventory for `main`
in that repository with no runs, then deactivates the copy.

A nonzero exit, zero tests or a skip leaves the rehearsal incomplete.
