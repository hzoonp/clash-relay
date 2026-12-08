#!/usr/bin/env python3
"""Rehash exactly one declared pin across our four CI targets, without installing it."""

from __future__ import annotations

import argparse
import difflib
import hashlib
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIN = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)==([0-9][A-Za-z0-9.!+_-]*)")
LINUX = (
    *tuple(f"manylinux_2_{v}_x86_64" for v in range(39, 4, -1)),
    "manylinux2014_x86_64",
    "manylinux2010_x86_64",
    "manylinux1_x86_64",
)
TARGETS = (("3.11", LINUX), ("3.12", LINUX), ("3.13", LINUX), ("3.12", ("win_amd64",)))


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def declared_pin(root: Path, requested: str) -> tuple[str, str, Path]:
    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    groups = (
        ("requirements.lock", data["project"]["dependencies"] + data["build-system"]["requires"]),
        ("requirements-dev.lock", data["project"]["optional-dependencies"]["dev"]),
    )
    matches = []
    for filename, values in groups:
        for value in values:
            match = PIN.fullmatch(value)
            if match and canonical(match[1]) == canonical(requested):
                matches.append((match[1], match[2], root / filename))
    if len(matches) != 1:
        raise ValueError(f"{requested}: expected one exact, direct metadata pin")
    return matches[0]


def collect_hashes(name: str, version: str, wheelhouse: Path | None) -> list[str]:
    # Only wheels are downloaded. No sdist, install, metadata build or dependency upgrades.
    source = (
        ["--no-index", "--find-links", str(wheelhouse.resolve())]
        if wheelhouse is not None
        else ["--index-url", "https://pypi.org/simple"]
    )
    hashes = set()
    for py, platforms in TARGETS:
        with tempfile.TemporaryDirectory() as workdir:
            cmd = [
                sys.executable,
                "-m",
                "pip",
                "--isolated",
                "--disable-pip-version-check",
                "download",
            ]
            cmd += ["--quiet", "--no-deps", "--only-binary=:all:", "--implementation", "cp"]
            cmd += ["--python-version", py, "--abi", "cp" + py.replace(".", "")]
            for platform in platforms:
                cmd += ["--platform", platform]
            subprocess.run([*cmd, *source, "--dest", workdir, f"{name}=={version}"], check=True)
            wheels = list(Path(workdir).glob("*.whl"))
            if len(wheels) != 1:
                raise ValueError(f"{name}: expected one wheel for {py}/{platforms[0]}")
            with wheels[0].open("rb") as stream:
                hashes.add(hashlib.file_digest(stream, "sha256").hexdigest())
    return sorted(hashes)


def replace_block(old: str, name: str, version: str, hashes: list[str]) -> str:
    # Keep includes, environment markers, comments, other pins and hashes byte-for-byte.
    lines = old.splitlines(keepends=True)
    found = []
    for i, line in enumerate(lines):
        m = re.fullmatch(r"([\w.-]+)==[\w.!+\-]+\s+\\\n", line)
        if m and canonical(m[1]) == canonical(name):
            found.append(i)
    if len(found) != 1:
        raise ValueError(f"{name}: expected one existing unmarked lock entry")
    start = found[0]
    end = start + 1
    while end < len(lines):
        line = lines[end].rstrip("\n")
        if not re.fullmatch(r"\s+--hash=sha256:[0-9a-f]{64}(?: \\)?", line):
            raise ValueError(f"{name}: unexpected lock block, refusing to overwrite")
        end += 1
        if not line.endswith("\\"):
            break
    else:
        raise ValueError(f"{name}: incomplete hash block")
    if not hashes or not all(re.fullmatch("[0-9a-f]{64}", h) for h in hashes):
        raise ValueError(f"{name}: invalid digest set")
    entries = [f"{name}=={version}", *(f"    --hash=sha256:{h}" for h in sorted(set(hashes)))]
    return "".join(lines[:start]) + " \\\n".join(entries) + "\n" + "".join(lines[end:])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "name", help="one build, runtime or dev requirement already pinned in pyproject.toml"
    )
    parser.add_argument(
        "--wheelhouse", type=Path, help="reviewed local wheels only; disables index access"
    )
    parser.add_argument(
        "--write", action="store_true", help="apply the displayed lock diff (default: preview)"
    )
    args = parser.parse_args()
    try:
        name, version, lock = declared_pin(ROOT, args.name)
        old = lock.read_text(encoding="utf-8")
        updated = replace_block(old, name, version, collect_hashes(name, version, args.wheelhouse))
        if updated != old:
            sys.stdout.writelines(
                difflib.unified_diff(
                    old.splitlines(True),
                    updated.splitlines(True),
                    fromfile=lock.name,
                    tofile=lock.name,
                )
            )
            if args.write:
                # All targets completed before changing the sole selected lock file.
                lock.write_text(updated, encoding="utf-8", newline="\n")
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"lock refresh failed: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
