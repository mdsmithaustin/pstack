import hashlib
from pathlib import Path
import sys

references = Path(__file__).absolute().parents[2] / "poteto-mode" / "references"
expected = {
    "gated-publish.md": "c0b14916be377ed160bed36c2066bf30264495096386a590f3fe2d1b925b27d3",
    "usage-limit-recovery.md": "51fa5815ced74741f865af2107d1e84d1c73b87bf271b188fb07d6f78847721b",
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
