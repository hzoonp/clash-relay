from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "branch_cleanup", Path(__file__).resolve().parents[1] / "scripts" / "branch_cleanup.py"
)
assert SPEC is not None and SPEC.loader is not None
cleanup = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cleanup)

REPO = "demo/project"
HEAD = "a" * 40
BASE = "b" * 40
MERGE = "c" * 40
NEW = "d" * 40


def branch(name="feature", sha=HEAD, protected=False):
    return {"name": name, "commit": {"sha": sha}, "protected": protected}


def pull(name="feature", sha=HEAD, target="main", repo=REPO):
    return {
        "head": {"ref": name, "sha": sha, "repo": {"full_name": repo}},
        "base": {"ref": target, "repo": {"full_name": REPO}},
        "merged_at": "2026-01-01",
        "merge_commit_sha": MERGE,
    }


def decision(candidate=None, opened=(), merged=(), ancestors=()):
    return cleanup.proof(
        candidate or branch(),
        REPO,
        "main",
        BASE,
        list(opened),
        list(merged),
        lambda tip, default: default == BASE and tip in ancestors,
    )


def test_proof_requires_reachability_or_exact_integrated_squash():
    assert decision(ancestors=[HEAD]) == "ancestor"
    assert decision(merged=[pull()], ancestors=[MERGE]) == "merged-pr"
    assert decision(merged=[pull()]) is None  # integration commit no longer on main
    assert decision(merged=[pull(target="release")], ancestors=[MERGE]) is None
    assert decision(merged=[pull(repo="other/project")], ancestors=[MERGE]) is None
    assert decision(branch(sha=NEW), merged=[pull()], ancestors=[MERGE]) is None


def test_never_delete_default_protected_or_open_pr_heads_and_bases():
    assert decision(branch(name="main"), ancestors=[HEAD]) is None
    assert decision(branch(protected=True), ancestors=[HEAD]) is None
    assert decision(branch(protected=None), ancestors=[HEAD]) is None
    assert decision(opened=[pull()], ancestors=[HEAD]) is None
    assert decision(opened=[pull(name="nested", target="feature")], ancestors=[HEAD]) is None


@pytest.mark.parametrize(
    ("apply", "current", "opened_again", "event_sha", "expected"),
    [
        (False, branch(), [], None, False),
        (True, branch(), [], None, True),
        (True, branch(sha=NEW), [], None, False),
        (True, branch(protected=True), [], None, False),
        (True, branch(), [pull()], None, False),
        (True, branch(), [], NEW, False),
        (True, branch(), [], HEAD, True),
    ],
)
def test_apply_and_janitor_event_contract(
    monkeypatch, apply, current, opened_again, event_sha, expected
):
    args = ["cleanup", "--repository", REPO, "--default", "main"]
    if apply:
        args.append("--apply")
    if event_sha is not None:
        args += ["--pr-number", "17", "--event-head", event_sha]
    monkeypatch.setattr(sys, "argv", args)
    opens = iter([[], opened_again])

    def pages(path):
        if "/branches?" in path:
            return [branch("main", BASE), branch()]
        return next(opens) if "state=open" in path else [pull()]

    monkeypatch.setattr(cleanup, "pages", pages)
    monkeypatch.setattr(cleanup, "ancestor", lambda sha, base: sha == MERGE)
    monkeypatch.setattr(
        cleanup.subprocess,
        "check_output",
        lambda cmd, **kw: json.dumps(pull() if "/pulls/" in cmd[-1] else current),
    )
    deleted = []
    monkeypatch.setattr(cleanup, "delete_tip", lambda name, sha: deleted.append((name, sha)))
    cleanup.main()
    assert deleted == ([("feature", HEAD)] if expected else [])


def test_leased_delete_in_local_bare_repository(tmp_path: Path, monkeypatch):
    # No HTTP or GitHub; origin is a newly-created temp directory.
    remote = tmp_path / "fixture.git"

    def git(*args, **kw):
        return subprocess.check_output(["git", *args], text=True, **kw).strip()

    git("init", "--bare", str(remote))
    monkeypatch.chdir(tmp_path)
    git("init")
    git("remote", "add", "origin", str(remote))
    tree = git("mktree", input="")
    env = dict(
        os.environ,
        GIT_AUTHOR_NAME="fixture",
        GIT_COMMITTER_NAME="fixture",
        GIT_AUTHOR_EMAIL="fixture@example.invalid",
        GIT_COMMITTER_EMAIL="fixture@example.invalid",
    )
    old = git("commit-tree", tree, "-m", "first", env=env)
    new = git("commit-tree", tree, "-p", old, "-m", "second", env=env)
    git("push", "origin", f"{new}:refs/heads/fixture")
    with pytest.raises(subprocess.CalledProcessError):
        cleanup.delete_tip("fixture", old)
    assert git("--git-dir", str(remote), "rev-parse", "refs/heads/fixture") == new
    cleanup.delete_tip("fixture", new)
    assert git("--git-dir", str(remote), "for-each-ref", "refs/heads/fixture") == ""
