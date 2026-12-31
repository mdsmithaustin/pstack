import hashlib
from pathlib import Path
import sys

references = Path(__file__).absolute().parents[2] / "poteto-mode" / "references"
expected = {
    "gated-publish.md": "45d3521107a599c45ed6fc39817ed1297f2569c65955c7e4cc58fb67725b89f3",
    "usage-limit-recovery.md": "cdda02e273efa3462c6092c907a48b16c6bac4cbee66bbd9d522f75f943b0bb6",
}

repair = "Preserve local edits and restore matching Gatekeeper and Poteto Mode skills."
for name, digest in expected.items():
    path = references / name
    try:
        contents = path.read_bytes()
    except OSError as error:
        sys.exit(f"Cannot read {path}: {error.strerror}. {repair}")
    if hashlib.sha256(contents).hexdigest() != digest:
        sys.exit(f"{path} differs from the reference Gatekeeper expects. {repair}")

print("Both Poteto Mode references match.")
