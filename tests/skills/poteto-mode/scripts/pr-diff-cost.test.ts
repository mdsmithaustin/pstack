import { expect, test } from "bun:test";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const script = fileURLToPath(new URL("../../../../skills/poteto-mode/scripts/pr-diff-cost.ts", import.meta.url));

function withRepo(run: (repo: {
  cwd: string;
  put: (path: string, text: string | Uint8Array) => void;
  commit: (message: string) => void;
  git: (...args: string[]) => string;
  cost: (...args: string[]) => string;
}) => void) {
  const cwd = mkdtempSync(join(tmpdir(), "pr-diff-cost-"));
  const git = (...args: string[]) => execFileSync("git", args, { cwd, encoding: "utf8" });
  const put = (path: string, text: string | Uint8Array) => {
    const file = join(cwd, path);
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(file, text);
  };
  const commit = (message: string) => {
    git("add", "-A");
    git("-c", "core.hooksPath=/dev/null", "commit", "-qm", message);
  };
  try {
    git("init", "-qb", "main");
    git("config", "user.name", "Fixture");
    git("config", "user.email", "fixture@example.com");
    git("config", "commit.gpgsign", "false");
    const cost = (...args: string[]) => execFileSync(process.execPath, [script, ...args], { cwd, encoding: "utf8" });
    run({ cwd, git, put, commit, cost });
  } finally {
    rmSync(cwd, { recursive: true, force: true });
  }
}

test("reports matched test file and line changes against the merge base", () => {
  withRepo(({ cwd, put, git, commit, cost }) => {
    put("pkg/test_a.py", "old\nkeep\n");
    put("spec/removed.py", "one\ntwo\n");
    put("spec/move.py", "same\n");
    put("spec/outgoing.py", "outgoing one\noutgoing two\noutgoing three\n");
    put("lib/incoming.py", "incoming one\nincoming two");
    commit("base");
    git("switch", "-qc", "feature");
    put("pkg/test_a.py", "new\nkeep\nnew again\n");
    put("lib/pack.test.ts", "new file\n");
    put("spec/binary", new Uint8Array([0, 1, 2]));
    rmSync(join(cwd, "spec/removed.py"));
    renameSync(join(cwd, "spec/move.py"), join(cwd, "spec/moved name.py"));
    renameSync(join(cwd, "spec/outgoing.py"), join(cwd, "lib/outgoing.py"));
    renameSync(join(cwd, "lib/incoming.py"), join(cwd, "lib/test_in[1].py"));
    commit("change");
    git("switch", "-q", "main");
    put("spec/base-only.py", "base only\n");
    commit("base advances");
    put("spec/uncommitted.py", "working tree\n");
    git("add", ".");
    const result = cost("main", "feature");
    expect(result).toContain("Tests: files +3 / -2, lines +5 / -6 (1 without text line counts).");
    expect(result).toContain("`pkg/test_a.py` (test/spec filename)");
    expect(result).toContain("`spec/moved name.py` (test/spec directory)");
    expect(result).toContain("`spec/outgoing.py` (test/spec directory)");
    expect(result).toContain("`lib/test_in[1].py` (test/spec filename)");
    expect(result).not.toContain("base-only");
    expect(result).not.toContain("uncommitted");
  });
});

test("reports trigger filters, workflow, job and step changes, and other CI paths", () => {
  withRepo(({ cwd, put, commit, cost }) => {
    put(".github/workflows/check.yml", `on: [pull_request, schedule]
jobs:
  lint:
    steps:
      - run: lint
      - run: lint
      - run: old
  legacy: {}
`);
    put(".github/workflows/old.yaml", "on: workflow_dispatch\n");
    commit("base");
    put(".github/workflows/check.yml", `on:
  pull_request:
  push:
    branches: [main]
jobs:
  lint:
    steps:
      - run: lint
      - run: new
  verify:
    steps:
      - run: verify
`);
    put(".github/workflows/new.yml", "on: workflow_call\n");
    put(".github/workflows/broken.yml", "jobs: [\n");
    rmSync(join(cwd, ".github/workflows/old.yaml"));
    put(".gitlab-ci.yml", "verify: {}\n");
    put("infra/custom pipeline.yml", "run: check\n");
    commit("change");
    const result = cost("HEAD^", "--ci-path", "infra/custom pipeline.yml");
    expect(result).toContain('trigger added `push` `{"branches":["main"]}`');
    expect(result).toContain("trigger removed `schedule`");
    expect(result).not.toContain("trigger added `pull_request`");
    expect(result).toContain("job added `verify`");
    expect(result).toContain("job removed `legacy`");
    expect(result).toContain("job `lint` steps +1 / -2");
    expect(result).toContain("`.github/workflows/new.yml` workflow added");
    expect(result).toContain("`.github/workflows/old.yaml` workflow removed");
    expect(result).toContain("CI config changed: `.github/workflows/broken.yml`, `.gitlab-ci.yml`, `infra/custom pipeline.yml`.");
  });
});

test("reports an edited workflow step with the same ID and name", () => {
  withRepo(({ put, commit, cost }) => {
    const workflow = (command: string) => `on: push
jobs:
  verify:
    steps:
      - id: smoke
        name: Smoke tests
        run: ${command}
      - id: cleanup
        run: echo cleanup
`;
    put(".github/workflows/check.yml", workflow("echo smoke"));
    commit("base");
    put(".github/workflows/check.yml", workflow("echo smoke && echo integration"));
    commit("change");
    const result = cost("HEAD^");
    expect(result).toContain("job `verify` step changed `smoke`");
    expect(result).not.toContain("cleanup");
  });
});

test("reports a matrix expansion for an existing workflow job", () => {
  withRepo(({ put, commit, cost }) => {
    const workflow = (versions: string) => `on: push
jobs:
  verify:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        python-version: [${versions}]
    steps:
      - run: python -m unittest
  lint:
    runs-on: ubuntu-latest
    steps:
      - run: echo lint
`;
    put(".github/workflows/check.yml", workflow('"3.12"'));
    commit("base");
    put(".github/workflows/check.yml", workflow('"3.12", "3.13"'));
    commit("change");
    expect(cost("HEAD^")).toBe("CI: `.github/workflows/check.yml` workflow changed, job changed `verify`.\n");
  });
});

test("reports workflow step reordering without counting it as additions or removals", () => {
  withRepo(({ put, commit, cost }) => {
    const smoke = `      - id: smoke
        run: echo smoke
`;
    const integration = `      - id: integration
        if: success()
        run: echo integration
`;
    const workflow = (steps: string) => `on: push
jobs:
  verify:
    runs-on: ubuntu-latest
    steps:
${steps}`;
    put(".github/workflows/check.yml", workflow(smoke + integration));
    commit("base");
    put(".github/workflows/check.yml", workflow(integration + smoke));
    commit("reorder steps");
    expect(cost("HEAD^")).toBe("CI: `.github/workflows/check.yml` workflow changed, job `verify` step order changed.\n");

    put(".github/workflows/check.yml", workflow("      - run: echo setup\n" + integration + smoke));
    commit("insert step");
    expect(cost("HEAD^")).toBe("CI: `.github/workflows/check.yml` workflow changed, job `verify` steps +1 / -0.\n");
  });
});

test("prints nothing for a source-only diff", () => {
  withRepo(({ put, commit, cost }) => {
    put("readme.md", "base\n");
    commit("base");
    put("app.ts", "export const value = 1;\n");
    commit("change");
    expect(cost("HEAD^")).toBe("");
  });
});
