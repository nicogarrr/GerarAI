"""Stage the pinned, complete Lean 4 ARM64 tree. No network, Docker or restart.

Usage: python3 scripts/ops/prepare_thesis_lean.py ARCHIVE [--stage EXISTING_PARENT]
No application configuration is loaded. On non-ARM hosts the archive can be
checked or extracted for inspection; the tool never executes the ARM binary.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path
from typing import BinaryIO

VERSION = "4.36.0"
ROOT = f"lean-{VERSION}-linux_aarch64"
SIZE = 609_060_873
SHA256 = "35471998152191ef809418ce5bf61f8fc5f209e5e3be05b48bdc4949fdb3e726"
REQUIRED = (
    "lib/lean/libInit_shared.so",
    "lib/lean/libleanshared_1.so",
    "lib/lean/libleanshared_2.so",
    "lib/lean/libleanshared.so",
    "lib/lean/Init.olean",
    "lib/lean/Init.olean.private",
    "lib/lean/Init.olean.server",
    "lib/lean/Init.ir",
)


def verify(handle: BinaryIO) -> None:
    meta = os.fstat(handle.fileno())
    if not stat.S_ISREG(meta.st_mode) or meta.st_size != SIZE:
        raise ValueError(f"Expected the official {SIZE}-byte Linux ARM64 archive")
    handle.seek(0)
    digest = hashlib.sha256()
    for chunk in iter(lambda: handle.read(1 << 20), b""):
        digest.update(chunk)
    if digest.hexdigest() != SHA256:
        raise ValueError("Lean archive SHA-256 mismatch")


def check_tree(root: Path) -> None:
    binary = root / "bin/lean"
    with binary.open("rb") as stream:
        header = stream.read(20)
    # ELF64 little-endian, e_machine=EM_AARCH64. Do not execute a
    # downloaded binary as part of the staging or cross-architecture check.
    if header[:6] != b"\x7fELF\x02\x01" or header[18:20] != b"\xb7\x00":
        raise ValueError("Expected an AArch64 ELF64 executable")
    if not (binary.stat().st_mode & stat.S_IXOTH):
        raise ValueError("The non-root container user needs executable access")
    for name in REQUIRED:
        entry = root / name
        if not entry.is_file() or entry.stat().st_size == 0:
            raise ValueError(f"Missing Lean runtime module: {name}")


def prepare(archive: Path, parent: Path | None) -> Path | None:
    with archive.open("rb") as handle:
        verify(handle)
        if parent is None:
            return None
        if not parent.is_absolute() or not parent.is_dir():
            raise ValueError("Use an existing, absolute staging directory")
        parent = parent.resolve(strict=True)
        dest = parent / ROOT
        if dest.exists() or dest.is_symlink():
            raise ValueError("Refusing to overwrite an existing runtime")
        if shutil.disk_usage(parent).free < 4 * (1 << 30):
            raise ValueError("At least 4 GiB free required after the archive download")
        # Same descriptor verified above, same filesystem for atomic publication.
        handle.seek(0)
        with tempfile.TemporaryDirectory(prefix=".staging-lean-", dir=parent) as tmp:
            subprocess.run(
                ["tar", "--extract", "--zstd", "--file=-", "--directory", tmp,
                 "--no-same-owner", "--no-same-permissions"],
                stdin=handle, check=True, timeout=300, umask=0o022,
                env={"PATH": os.defpath, "LC_ALL": "C"},
            )
            root = Path(tmp) / ROOT
            check_tree(root)
            if dest.exists() or dest.is_symlink():
                raise ValueError("The destination changed during extraction")
            root.rename(dest)
        return dest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--stage", type=Path, help="Extract only into a new versioned subdirectory")
    opts = parser.parse_args()
    try:
        root = prepare(opts.archive, opts.stage)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(2, f"Lean preparation failed: {error}\n")
    print(f"Verified Linux ARM64 archive: {SHA256}")
    if root is not None:
        print(f"Staged, not executed or activated: {root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
