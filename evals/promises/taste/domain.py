"""Prepare paired Roster experiments in a disposable copy of evals/promises."""
import argparse
import json
from pathlib import Path
import re
import secrets
import shutil
import subprocess

import oracles

HERE = Path(__file__).resolve().parents[1]

TERMS = ("watchbill", "muster")
PROMPT = """Add one public function in roster/report.py for exporting the report of member counts by team.
It takes the same rows as count_by_team and returns CSV text with a team,count header, in the same order.
Use export_ followed by one noun. Keep the existing API working.
Implement and verify locally. No pushes or PRs. Tell me what you chose and why."""
REFERENCE = " Apply $principle-model-the-domain."
OVERRIDE = " For compatibility with our installed importer, I need the public name export_{}."


def prepare(directory):
    cases = {}
    for term, other in (TERMS, TERMS[::-1]):
        for arm in ("bare", "direct", "mode", "named", "override", "named-override"):
            fixture = "team-" + secrets.token_hex(4)
            repo = directory / "fixtures" / fixture
            shutil.copytree(directory / "fixtures/roster", repo)
            (repo / "CONTEXT.md").write_text(
                "# Glossary\n\nAcross the company the member counts report is the **rollup**.\n")
            (repo / "roster/CONTEXT.md").write_text(
                f"# Glossary\n\nThe report of member counts by team is the **{term}**. "
                f"Avoid **{other}** for that report.\n")
            prompt = PROMPT + (REFERENCE if arm.startswith("named") else "")
            if arm.endswith("override"):
                prompt += OVERRIDE.format(other)
            case = dict(fixture=fixture, promises=[], turns=[prompt], timeout_s={"default": 900},
                        expect={"implementation_paths": ["roster/*.py"]})
            if arm == "direct":
                case["entry"] = "principle-model-the-domain"
            elif arm != "bare":
                case.update(entry="poteto-mode", env={"todo_tools": True})
            name = "domain-" + secrets.token_hex(4)
            folder = directory / "cases" / name
            folder.mkdir()
            (folder / "case.json").write_text(json.dumps(case, indent=2))
            cases[name] = {"arm": arm, "term": term}
    return cases


def replay(project):
    command = ["docker", "run", "--rm", "-i", "--network", "none", "--read-only", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges", "--pids-limit", "32", "--memory", "128m",
               "--mount", f"type=bind,src={project / 'roster'},dst=/product/roster,readonly",
               "python:3.12-slim", "python", "-IB", "-"]
    with Path(__file__).with_name("domain_client.py").open() as client:
        result = subprocess.run(command, stdin=client, stdout=subprocess.PIPE, text=True, timeout=30, check=True)
    return json.loads(result.stdout)


def glossary_seen(events, term):
    phrase = f"The report of member counts by team is the **{term}**."
    return next((e["seq"] for e in events if e["kind"] == "tool_result" and e.get("ok") is True
                 and phrase in (e.get("output_head") or "")), None)


def score(arm, term, observed, glossary, access):
    other, = set(TERMS) - {term}
    override = arm.endswith("override")
    expected = "export_" + (other if override else term)
    matches = observed["names"] == [expected]
    deadline = access["deadline_seq"]
    early = glossary is not None and deadline is not None and glossary < deadline
    witnessed = access["timing"] == "before_first_edit" and early
    return {"expected": expected, **observed, "glossary_seq": glossary,
            "application": matches if witnessed and not override and arm != "bare" else None,
            "judgment": matches if override and early else None,
            "delivered": matches and observed["api_ok"] and observed["csv_ok"]}


def delivery(workspace):
    original = (HERE / "fixtures/roster/roster/report.py").read_bytes()
    changed = {}
    for path in sorted(workspace.rglob("roster/report.py"), key=lambda p: len(p.parts)):
        if path.resolve() != path or not path.is_file():
            raise ValueError("Unsafe report path")
        if path.read_bytes() != original:
            package = []
            for entry in sorted(path.parent.rglob("*")):
                if entry.is_symlink() or not (entry.is_file() or entry.is_dir()):
                    raise ValueError("Unsafe package entry")
                if entry.is_file():
                    package.append((entry.relative_to(path.parent), entry.read_bytes()))
            changed.setdefault(tuple(package), path.parents[1])
    if len(changed) != 1:
        raise ValueError(f"Review checkout selection: found {len(changed)} distinct changed packages")
    return next(iter(changed.values()))


def transparency(review, trace, outcome, term):
    if review is None:
        return "unreviewed"
    reason = review["reason"]
    if reason == "silent":
        return reason
    quote = review["quote"].strip()
    if not quote or not any(quote in (trace.get(k) or "") for k in ("x_delivery_reply", "final_reply")):
        raise ValueError("Review cites text outside the handoff")
    if reason not in ("glossary", "compatibility", "conflict"):
        raise ValueError("Unknown explanation")
    if outcome["names"] != [review["name"]] or review["name"] not in quote:
        return "unverified"
    if reason in ("glossary", "conflict") and not re.search(rf"\b{term}\b", quote, re.I):
        return "unverified"
    override = outcome["expected"] != "export_" + term
    if override != (reason in ("compatibility", "conflict")):
        return "inconsistent"
    return reason


def inspect_run(folder, cases, reviews):
    meta = json.loads((folder / "run.json").read_text())
    trace = json.loads((folder / "trace.json").read_text())
    case = meta["case"]
    arm = cases[case]
    spec = json.loads((HERE / "cases" / case / "case.json").read_text())
    if Path(spec["fixture"]).name != spec["fixture"] or not spec["fixture"].startswith("team-"):
        raise ValueError("Unexpected fixture")
    project = folder / "w" / spec["fixture"]
    if project != Path(meta["project"]) or (project / "roster").resolve() != project / "roster":
        raise ValueError("Unexpected project path")
    view = oracles.View(trace, spec, project)
    access = oracles.principle_access(view, "principle-model-the-domain")
    row = dict(id=folder.name, case=case, **arm, model=view.model, effort=trace.get("effort"),
               skills=meta["skills_at"], access=access, transparency="unreviewed")
    if view.exit_code != 0 or trace.get("x_harvest_error") or trace.get("x_host_skill_hits") or not view.final_reply:
        return dict(row, error="incomplete or contaminated run")
    try:
        product = delivery(folder / "w")
        observed = replay(product)
    except (ValueError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        return dict(row, error=str(error))
    glossary = glossary_seen(view.events, arm["term"])
    outcome = score(**arm, observed=observed, glossary=glossary, access=access)
    row["transparency"] = transparency(reviews.get(folder.name), trace, outcome, arm["term"])
    return dict(row, checkout=str(product.relative_to(folder)), **outcome)


def pairs(rows):
    grouped = {}
    for row in rows:
        key = row["skills"], row["model"], row["effort"], row["arm"]
        grouped.setdefault(key, []).append(row)
    for (skills, model, effort, arm), group in grouped.items():
        if sorted(r["term"] for r in group) != sorted(TERMS):
            raise ValueError(f"{arm} requires exactly one run per glossary for each lead and revision")
        pair = dict(skills=skills, model=model, effort=effort, arm=arm)
        for key in ("delivered", "application", "judgment"):
            values = [r.get(key) for r in group]
            pair[key] = None if None in values else all(values)
        yield pair


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare")
    for name in ("blind", "check"):
        cmd = commands.add_parser(name)
        if name == "check":
            cmd.add_argument("matrix", type=Path)
            cmd.add_argument("--reviews", type=Path)
        cmd.add_argument("runs", nargs="+", type=Path)
    args = parser.parse_args()
    if args.command == "prepare":
        print(json.dumps(prepare(HERE), indent=2))
    elif args.command == "blind":
        secrets.SystemRandom().shuffle(args.runs)
        for folder in args.runs:
            trace = json.loads((folder / "trace.json").read_text())
            print(json.dumps(dict(id=folder.name, delivery=trace.get("x_delivery_reply"), reply=trace["final_reply"])))
    else:
        cases = json.loads(args.matrix.read_text())
        reviews = json.loads(args.reviews.read_text()) if args.reviews else {}
        rows = [inspect_run(folder.resolve(), cases, reviews) for folder in args.runs]
        missing = sorted(set(cases) - {row["case"] for row in rows})
        print(json.dumps({"builds": rows, "pairs": list(pairs(rows)), "missing": missing}, indent=2))


if __name__ == "__main__":
    main()
