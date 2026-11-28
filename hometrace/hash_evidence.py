"""HomeTrace evidence hashing.

Create a SHA-256 manifest for every file in a case folder, or verify that the
files still match an existing manifest. If the folder holds source_hashes.txt
(sha256sum output from the acquisition host), both actions also check the files
against it.

Usage:
    python hash_evidence.py create <case_folder> [--examiner NAME]
    python hash_evidence.py verify <case_folder>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

MANIFEST = "manifest.sha256.json"
SOURCE = "source_hashes.txt"
SKIP = {MANIFEST, "notes.md"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def evidence_files(case: Path) -> list[Path]:
    return sorted(p for p in case.rglob("*") if p.is_file() and p.name not in SKIP)


def check_source(case: Path, digests: dict[str, str]) -> bool:
    """Compare against the sha256sum list made at acquisition. True if all match."""
    src = case / SOURCE
    if not src.exists():
        return True
    ok = True
    listed = 0
    for line in src.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        h, _, name = line.strip().partition(" ")
        name = name.strip().lstrip("*")   # sha256sum marks binary mode with '*'
        listed += 1
        got = digests.get(name)
        if got is None:
            print(f"SOURCE    {name}: listed in {SOURCE} but not in the case folder")
            ok = False
        elif got != h.strip().lower():
            print(f"SOURCE    {name}: does NOT match {SOURCE}")
            ok = False
    print(f"Source check: {listed} file(s) in {SOURCE}, " + ("all match" if ok else "MISMATCH"))
    return ok


def create(case: Path, examiner: str) -> int:
    manifest_path = case / MANIFEST
    if manifest_path.exists():
        print(f"Refusing to overwrite existing {manifest_path}. "
              "Verify it instead, or move it aside deliberately.")
        return 1
    files = evidence_files(case)
    if not files:
        print(f"No files found in {case}")
        return 1
    entries = []
    for p in files:
        digest = sha256_file(p)
        rel = p.relative_to(case).as_posix()
        entries.append({"file": rel, "bytes": p.stat().st_size, "sha256": digest})
        print(f"{digest}  {rel}")
    manifest = {
        "case": case.name,
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "examiner": examiner,
        "algorithm": "SHA-256",
        "files": entries,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\nManifest written: {manifest_path}")
    print(f"Manifest SHA-256: {sha256_file(manifest_path)}  (record this in your notes)")
    return 0 if check_source(case, {e["file"]: e["sha256"] for e in entries}) else 2


def verify(case: Path) -> int:
    manifest_path = case / MANIFEST
    if not manifest_path.exists():
        print(f"No manifest in {case}. Run 'create' first.")
        return 1
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    ok = True
    listed = set()
    digests: dict[str, str] = {}
    for e in manifest["files"]:
        listed.add(e["file"])
        p = case / e["file"]
        if not p.exists():
            print(f"MISSING   {e['file']}")
            ok = False
            continue
        actual = sha256_file(p)
        digests[e["file"]] = actual
        if actual == e["sha256"]:
            print(f"OK        {e['file']}")
        else:
            print(f"CHANGED   {e['file']}\n  expected {e['sha256']}\n  actual   {actual}")
            ok = False
    for p in evidence_files(case):
        rel = p.relative_to(case).as_posix()
        if rel not in listed:
            print(f"NEW FILE  {rel} (not in manifest)")
            ok = False
    ok = check_source(case, digests) and ok
    print("\nResult:", "ALL FILES VERIFIED" if ok else "VERIFICATION FAILED")
    return 0 if ok else 2


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["create", "verify"])
    ap.add_argument("case_folder", type=Path)
    ap.add_argument("--examiner", default="Proma")
    a = ap.parse_args()
    if not a.case_folder.is_dir():
        print(f"Not a folder: {a.case_folder}")
        return 1
    return create(a.case_folder, a.examiner) if a.action == "create" else verify(a.case_folder)


if __name__ == "__main__":
    sys.exit(main())
