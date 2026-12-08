from __future__ import annotations

import hashlib
import importlib.util
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest


@pytest.fixture
def helper(repo_root: Path):
    source = repo_root / "scripts" / "refresh_dependency_lock.py"
    spec = importlib.util.spec_from_file_location("refresh_dependency_lock", source)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_metadata_group_and_normalized_names(helper, repo_root):
    assert helper.declared_pin(repo_root, "pYYaml")[-1].name == "requirements.lock"
    assert helper.declared_pin(repo_root, "pytest_cov")[-1].name == "requirements-dev.lock"
    with pytest.raises(ValueError, match="exact, direct"):
        helper.declared_pin(repo_root, "transitive-only")


def test_offline_matrix_and_hash_union(helper, tmp_path, monkeypatch):
    targets = []

    def download(cmd, *, check):
        assert check and "--no-deps" in cmd and "--only-binary=:all:" in cmd
        assert "--no-index" in cmd and "--find-links" in cmd and "--index-url" not in cmd
        version = cmd[cmd.index("--python-version") + 1]
        win = "win_amd64" in cmd
        targets.append((version, win))
        (Path(cmd[cmd.index("--dest") + 1]) / "demo.whl").write_bytes(b"win" if win else b"linux")

    monkeypatch.setattr(helper.subprocess, "run", download)
    actual = helper.collect_hashes("demo", "1.2.3", tmp_path)
    assert actual == sorted(hashlib.sha256(b).hexdigest() for b in (b"win", b"linux"))
    assert targets == [("3.11", False), ("3.12", False), ("3.13", False), ("3.12", True)]


def test_only_selected_block_changes_and_second_run_is_stable(helper):
    digest = "0" * 64
    head = (
        '-r requirements.lock\n# keep\ncolorama==0.4.6 ; sys_platform == "win32" \\\n    --hash=sha256:'
        + digest
        + "\n"
    )
    old = head + "Test==1 \\\n    --hash=sha256:" + digest + "\n"
    new = helper.replace_block(old, "test", "2", ["2" * 64, "1" * 64, "2" * 64])
    assert new.startswith(head + "test==2 ")
    assert new.count("--hash=sha256:") == 3
    assert new == helper.replace_block(new, "test", "2", ["1" * 64, "2" * 64])
    with pytest.raises(ValueError):
        helper.replace_block(old, "colorama", "1", [digest])


def test_failed_target_never_writes_lock(helper, tmp_path, monkeypatch):
    lock = tmp_path / "requirements.lock"
    lock.write_text("original\n")
    monkeypatch.setattr(helper, "declared_pin", lambda *_: ("sample", "1", lock))

    def unavailable(*_):
        raise subprocess.CalledProcessError(1, ["pip", "download"])

    monkeypatch.setattr(helper, "collect_hashes", unavailable)
    monkeypatch.setattr(sys, "argv", ["refresh_dependency_lock.py", "sample", "--write"])
    with pytest.raises(SystemExit) as exit:
        helper.main()
    assert exit.value.code == 1
    assert lock.read_text() == "original\n"


def test_pip_reads_only_a_local_fictional_wheel_on_all_targets(helper, tmp_path):
    wheel = tmp_path / "lockfixture-1.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr(
            "lockfixture-1.0.dist-info/METADATA",
            "Metadata-Version: 2.1\nName: lockfixture\nVersion: 1.0\n",
        )
        archive.writestr(
            "lockfixture-1.0.dist-info/WHEEL",
            "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        )
        archive.writestr("lockfixture-1.0.dist-info/RECORD", "")
    assert helper.collect_hashes("lockfixture", "1.0", tmp_path) == [
        hashlib.sha256(wheel.read_bytes()).hexdigest()
    ]
