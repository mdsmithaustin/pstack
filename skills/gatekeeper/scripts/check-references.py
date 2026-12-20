import hashlib
from pathlib import Path
import sys

references = Path(__file__).absolute().parents[2] / "poteto-mode" / "references"
expected = {
    "gated-publish.md": "a622a4f7c54a36119805c6e4c41647b7cc3f1ba71e1f41d2efd8a11b8e356cfa",
    "usage-limit-recovery.md": "9c42c8115b71901e916ef57a35cb02781d550247188d60bd0b4164759aaff0a5",
}

for name, digest in expected.items():
    path = references / name
    try:
        contents = path.read_bytes()
    except OSError as error:
        sys.exit(f"Cannot read {path}: {error.strerror}")
    if hashlib.sha256(contents).hexdigest() != digest:
        sys.exit(f"{path} differs from the reference Gatekeeper expects.")

print("Both Poteto Mode references match.")
