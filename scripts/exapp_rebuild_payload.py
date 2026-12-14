"""Read-only ExApp rebuild evidence for independently built local images.

Compare deployed application and installed Python payload bytes, not image
timestamps or layer serialization. Run inside a disposable image offline.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import stat
import sys
import sysconfig


def tree_fingerprint(root: Path) -> dict:
    if not root.is_dir() or root.is_symlink():
        raise ValueError("Expected an installed payload directory")
    records = []
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if "__pycache__" in relative.parts or path.suffix in {".pyc", ".pyo"}:
            continue
        st = path.lstat()
        if stat.S_ISDIR(st.st_mode):
            kind, digest = "directory", ""
        elif stat.S_ISLNK(st.st_mode):
            kind = "symlink"
            digest = hashlib.sha256(os.fsencode(os.readlink(path))).hexdigest()
        elif stat.S_ISREG(st.st_mode):
            kind = "file"
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
        else:
            raise ValueError("Unexpected special file in immutable payload")
        records.append([relative.as_posix(), kind, stat.S_IMODE(st.st_mode), digest])
    if not any(row[1] == "file" for row in records):
        raise ValueError("Empty immutable payload")
    encoded = json.dumps(records, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return {"entry_count": len(records), "sha256": hashlib.sha256(encoded).hexdigest()}


def installed_payload() -> dict:
    root = Path("/app")
    for required in ("nextcloud_exapp/main.py", "nextcloud_exapp/dist/index.html",
                     "nextcloud_exapp/dist/user.html", "requirements.lock",
                     "requirements.hashed.lock"):
        if not (root / required).is_file():
            raise ValueError("Required ExApp payload missing")
    sites = {Path(sysconfig.get_path(kind)) for kind in ("purelib", "platlib")}
    site_records = {path.name: tree_fingerprint(path) for path in sorted(sites)}
    if len(site_records) != len(sites):
        raise ValueError("Ambiguous Python installation paths")
    packages = sorted((dist.metadata["Name"], dist.version) for dist in importlib.metadata.distributions())
    if not packages:
        raise ValueError("Missing installed distributions")
    locks = {}
    for name in ("requirements.lock", "requirements.hashed.lock"):
        locks[name] = hashlib.sha256((root / name).read_bytes()).hexdigest()
    return {
        "platform": platform.machine(),
        "python_version": platform.python_version(),
        "app": tree_fingerprint(root / "nextcloud_exapp"),
        "site_packages": site_records,
        "package_versions": packages,
        "locks": locks,
    }


def main():
    if len(sys.argv) != 1:
        raise SystemExit("No arguments expected")
    print(json.dumps(installed_payload(), sort_keys=True))


if __name__ == "__main__":
    main()
