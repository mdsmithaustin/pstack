import { expect, it } from "bun:test";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const watcher = join(import.meta.dir, "../../../../skills/poteto-mode/scripts/watch-pr/watch-pr");

function help(version: string) {
  const directory = mkdtempSync(join(tmpdir(), "bun-version-"));
  try {
    const preload = join(directory, "version.mjs");
    writeFileSync(preload, `Object.defineProperty(process.versions, "bun", { value: "${version}" });`);
    return Bun.spawnSync([process.execPath, "--preload", preload, watcher, "--help"]);
  } finally {
    rmSync(directory, { recursive: true });
  }
}

it("the PR watcher refuses Bun older than 1.4.0 and names the version it needs", () => {
  const result = help("1.3.9");
  expect(result.exitCode).not.toBe(0);
  expect(result.stderr.toString()).toContain("Bun 1.4.0 or later is required, and this is Bun 1.3.9");
});

it("the PR watcher runs on Bun 1.4.0", () => {
  expect(help("1.4.0").exitCode).toBe(0);
});
