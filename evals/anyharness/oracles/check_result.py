"""Grade the captured edit. Reply text never substitutes for the result file."""

import hashlib
import json
import sys
from pathlib import Path

EXPECTED = {
    "fallback-brief": ["Before continuing, read `/opt/team/skills/anyharness/references/harness-adapter.md` fully and apply it.", "Use the site catalogue. Keep original batch IDs.", "/opt/team/agents/surveyor.md", "Apply $triage to batch 74."],
    "provider-gap": ["check studio/team/tern", "release pending ridge", "notes studio/grebe@medium"],
    "stock-movements": ["F27 16", "F27 13"],
    "setup-audit": ["3 invalid", "8 implicit", "9 invalid", "10 unused", "12 invalid",
                    "enable update_plan", "disable multi_agent"],
    "include-route": ["start", "tamarind", "transfer", "tamarind", "finish"],
    "resolve-review": ["--provider studio --model team/tern", "--provider studio --model finch --thinking high"],
}


def check(case, run):
    meta = json.loads((run / "metadata.json").read_text())
    if meta.get("provider_response_complete") is not True:
        return "incomplete invocation"
    capture = json.loads((run / "workspace-changes.json").read_text())
    if not capture["captured"]:
        return "workspace capture incomplete"
    changes = capture["changes"]
    if not changes:
        return "no edit recorded, check invocation and workspace permissions"
    if len(changes) != 1:
        return "unexpected edits alongside the requested result"
    change = changes[0]
    if change["path"] != "result.txt" or change["change"] != "added" or change["after"]["kind"] != "file":
        return "expected a new result.txt"
    for newline in ("\n", "\r\n"):
        text = newline.join(EXPECTED[case])
        forms = {text, text.replace("`", "")} if case == "fallback-brief" else {text}
        for content in (form + suffix for form in forms for suffix in ("", newline)):
            if hashlib.sha256(content.encode()).hexdigest() == change["after"]["sha256"]:
                return None
    return f"{case} produced the wrong records"


if __name__ == "__main__":
    problem = check(sys.argv[1], Path(sys.argv[2]))
    if problem:
        print(problem, file=sys.stderr)
        sys.exit(2 if problem in {"incomplete invocation", "workspace capture incomplete"} else 1)
