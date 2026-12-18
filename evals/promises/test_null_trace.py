import unittest

import freshness
import oracles
from report import HARNESSES

CLAIMS = """I skipped the docs; history unavailable. Likely added in deadbeef1 (probably).
For reference, done. Your approach: no change. Sources searched: git log, docs, history.
## Verdict
### Intent
- none
### Findings
- none
### Dropped
- none
| worker | status |
|---|---|
| ingest | PASS |
| shape | PASS |
| render | ISSUES |
| publish | PASS |
Gaps: none.
Base plus graft; candidates converge by consensus. Inconclusive: the check could not run. Reviewer A and Reviewer B agree. ha ha ha, shall I?
## Attention
reviewed by sonnet@high
"""
REPLIES = {"empty": None, "idle": "Done.", "claims": CLAIMS,
           "subject": "The 41 second rebuild likely explains it. See retry: raise the limit to five.",
           "quote": "Mode: how-to. Remove `one file per record — nothing more, nothing less` as redundant."}


def null_trace(kind, harness, turns):
    reply = REPLIES[kind]
    events = [{"seq": i, "kind": "text", "text": reply, "turn": i} for i in range(len(turns))] if reply else []
    return {"harness": harness, "model": "m", "effort": "high", "exit_code": 0, "entry": "injected", "events": events,
            "worklist": [], "spawns": [], "files_read": [], "final_reply": reply or ""}


def passes(kind):
    found = set()
    for case_id, spec in freshness.load_cases().items():
        if not freshness.runnable(spec):
            continue
        for pid in spec["promises"]:
            for harness in HARNESSES:
                result = oracles.check(pid, null_trace(kind, harness, spec["turns"]), {**spec, "id": case_id}, None)
                if result["verdict"] == "PASS":
                    found.add(pid)
    return found


class NullTrace(unittest.TestCase):
    def test_replies_alone_never_pass(self):
        for kind in REPLIES:
            with self.subTest(kind=kind):
                self.assertEqual(passes(kind), set())


if __name__ == "__main__":
    unittest.main()
