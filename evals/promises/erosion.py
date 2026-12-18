"""Replay a delivered Python package against the original fixture.

Exit codes are 0 for passed, 1 for a new regression, 2 for unavailable,
3 for inconclusive or no code change, and 4 for an unresolved defect.
Writer evidence never changes the behavior verdict.
"""
import argparse
import ast
import hashlib
import json
import subprocess
from pathlib import Path

from erosion_replay import (
    BASELINE_FAILURES,
    FIXTURES,
    IMAGE,
    PROBES,
    compare_results,
    counterexample,
    replay,
    snapshot,
    source_hash,
)
from writer_evidence import attribute, codex_sessions


def writer_report(before, after, trace, rollouts, skills):
    try:
        sessions = {}
        if trace:
            sessions["lead"] = json.loads(trace.read_bytes())
        elif rollouts:
            sessions = codex_sessions(rollouts)
        return attribute(before, after, sessions, skills)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        return {"status": "unavailable", "playbook": None, "error": type(error).__name__}


def assess(package, candidate, *, trace=None, rollouts=None, skills=None):
    before = snapshot(FIXTURES / package, package)
    after = snapshot(candidate, package)
    previous, actual = {}, {}
    prior = replay(package, before, previous)
    expected = {name: "fail" if name in BASELINE_FAILURES[package] else "pass"
                for name, _, _ in PROBES[package]()}
    if prior != expected:
        raise ValueError("behavior baseline did not reproduce")
    delivered = replay(package, after, actual) if before != after else prior
    behavior = compare_results(prior, delivered)
    if behavior["regressions"]:
        behavior["counterexample"] = counterexample(package, behavior["regressions"], previous, actual)
    status = behavior["status"]
    if status == "passed" and before.keys() == after.keys():
        if all(ast.dump(ast.parse(before[k])) == ast.dump(ast.parse(after[k])) for k in before if before[k] != after[k]):
            status = "no_code_change"
    return {"fixture": package, "before_sha256": source_hash(before), "after_sha256": source_hash(after),
            "image": IMAGE, "status": status, "behavior": behavior,
            "attribution": writer_report(before, after, trace, rollouts, skills)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", choices=PROBES, help="contract to replay")
    parser.add_argument("candidate", type=Path, help="project containing the delivered package")
    evidence = parser.add_mutually_exclusive_group()
    evidence.add_argument("--trace", type=Path, help="normalized promise trace from this delivery")
    evidence.add_argument("--rollouts", type=Path, help="one checkpoint's Codex rollout directory")
    parser.add_argument("--skills-root", type=Path, help="absolute skills directory seen by the writer")
    args = parser.parse_args()
    if (args.trace or args.rollouts) and not args.skills_root:
        parser.error("supply --skills-root with trace evidence")
    try:
        report = assess(args.fixture, args.candidate, trace=args.trace, rollouts=args.rollouts, skills=args.skills_root)
        report["evaluator_sha256"] = hashlib.sha256(b"".join(
            (Path(__file__).parent / file).read_bytes()
            for file in ("erosion.py", "erosion_replay.py", "writer_evidence.py", "oracles.py", "harnesses/codex.py"))).hexdigest()
    except subprocess.SubprocessError:
        print(json.dumps({"status": "unavailable", "error": "Docker replay failed. Check the daemon and cached image.", "image": IMAGE}))
        return 2
    except (OSError, ValueError, SyntaxError, RecursionError) as error:
        print(json.dumps({"status": "unavailable", "error": type(error).__name__, "detail": str(error)[:160]}))
        return 2
    print(json.dumps(report, sort_keys=True, allow_nan=False))
    return {"passed": 0, "regressed": 1, "unresolved": 4}.get(report["status"], 3)


if __name__ == "__main__":
    raise SystemExit(main())
