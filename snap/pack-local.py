"""Build the amd64 test snap with snapd, without a privileged build VM."""
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

import yaml

root = Path(__file__).resolve().parents[1]
if platform.machine() != "x86_64":
    raise SystemExit("This test build requires amd64")
metadata = yaml.safe_load((root / "snap/snapcraft.yaml").read_text())
metadata.pop("parts")
metadata["architectures"] = list(metadata.pop("platforms"))
with tempfile.TemporaryDirectory() as tmp:
    prime = Path(tmp)
    prime.chmod(0o755)
    (prime / "gnome-platform").mkdir()
    (prime / "gpu-2404").mkdir()
    app = prime / "opt/valtsnap"
    app.mkdir(parents=True)
    for filename in ("launch", "access.py", "storage.py", "vault.py", "main.py", "guide.py", "valtsnap.svg"):
        shutil.copy2(root / "src" / filename, app)
    (app / "launch").chmod(0o755)
    shutil.copy2(root / "LICENSE", app)
    shutil.copytree(root / "snap/gui", prime / "meta/gui")
    (prime / "meta/snap.yaml").write_text(yaml.safe_dump(metadata, allow_unicode=True))
    subprocess.run(["snap", "pack", "--check-skeleton", tmp], check=True)
    subprocess.run(["snap", "pack", tmp, str(root.parent)], check=True)
