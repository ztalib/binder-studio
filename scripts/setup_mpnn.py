"""Install a pinned public ProteinMPNN runtime into Studio's local tools folder."""

from pathlib import Path
from urllib.request import urlopen
import hashlib
import json

REVISION = "8907e6671bfbfc92303b5f79c4b5e6ce47cdef57"
FILES = (
    "protein_mpnn_run.py",
    "protein_mpnn_utils.py",
    "vanilla_model_weights/v_48_020.pt",
    "LICENSE",
)
root = Path(".studio/tools/ProteinMPNN")
manifest = {
    "repository": "https://github.com/dauparas/ProteinMPNN",
    "revision": REVISION,
    "files": {},
}
for name in FILES:
    output = root / name
    output.parent.mkdir(parents=True, exist_ok=True)
    data = urlopen(
        f"https://raw.githubusercontent.com/dauparas/ProteinMPNN/{REVISION}/{name}",
        timeout=60,
    ).read()
    output.write_bytes(data)
    manifest["files"][name] = hashlib.sha256(data).hexdigest()
(root / "installation.json").write_text(json.dumps(manifest, indent=2) + "\n")
print("Pinned ProteinMPNN files installed in", root)
