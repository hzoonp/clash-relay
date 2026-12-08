"""Delete only integrated branch tips, conditionally on their inspected object IDs."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from collections.abc import Callable
from urllib.parse import quote


def pages(endpoint: str) -> list[dict]:
    raw = subprocess.check_output(["gh", "api", "--paginate", "--slurp", endpoint], text=True)
    return [row for page in json.loads(raw) for row in page]


def oid(value: object) -> bool:
    return (
        isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{40}", value)) and value != "0" * 40
    )


def ancestor(tip: str, base: str) -> bool:
    return (
        subprocess.run(["git", "merge-base", "--is-ancestor", tip, base], check=False).returncode
        == 0
    )


def side_repo(side: dict) -> str | None:
    return (side.get("repo") or {}).get("full_name")


def has_open_pr(name: str, repository: str, pulls: list[dict]) -> bool:
    return any(
        side_repo(side) == repository and side.get("ref") == name
        for pull in pulls
        for side in (pull["head"], pull["base"])
    )


def proof(
    branch: dict,
    repository: str,
    default: str,
    base_sha: str,
    opened: list[dict],
    merged: list[dict],
    is_ancestor: Callable[[str, str], bool],
) -> str | None:
    name = branch["name"]
    tip = branch["commit"]["sha"]
    if (
        name == default
        or branch.get("protected") is not False
        or not oid(tip)
        or not oid(base_sha)
        or has_open_pr(name, repository, opened)
    ):
        return None
    if is_ancestor(tip, base_sha):
        return "ancestor"
    # For squash/rebase the original head need not be an ancestor. Accept only
    # the exact merged PR head and an integration commit still present on default.
    for pull in merged:
        head, base, merge_sha = pull["head"], pull["base"], pull.get("merge_commit_sha")
        if (
            pull.get("merged_at")
            and side_repo(head) == repository
            and (head.get("ref"), head.get("sha")) == (name, tip)
            and side_repo(base) == repository
            and base.get("ref") == default
            and oid(merge_sha)
            and is_ancestor(merge_sha, base_sha)
        ):
            return "merged-pr"
    return None


def delete_tip(name: str, tip: str) -> None:
    ref = f"refs/heads/{name}"
    if not oid(tip):
        raise ValueError("refusing deletion without an immutable expected SHA")
    subprocess.run(["git", "check-ref-format", ref], check=True)
    # One server-side compare-and-delete, never REST DELETE after a local check.
    subprocess.run(
        ["git", "push", "--no-follow-tags", f"--force-with-lease={ref}:{tip}", "origin", f":{ref}"],
        check=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--default", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--pr-number", type=int)
    parser.add_argument("--event-head")
    args = parser.parse_args()
    root = f"repos/{args.repository}"
    if (args.pr_number is None) != (args.event_head is None):
        parser.error("--pr-number and --event-head must be used together")
    if args.pr_number is not None and (args.pr_number < 1 or not oid(args.event_head)):
        parser.error("invalid merged-PR event identity")

    branches = pages(f"{root}/branches?per_page=100")
    base_sha = next(
        branch["commit"]["sha"] for branch in branches if branch["name"] == args.default
    )
    if not oid(base_sha):
        raise ValueError("default branch has no verified SHA")
    opened = pages(f"{root}/pulls?state=open&per_page=100")
    if args.pr_number is not None:
        pull = json.loads(
            subprocess.check_output(["gh", "api", f"{root}/pulls/{args.pr_number}"], text=True)
        )
        head, base = pull["head"], pull["base"]
        if not (
            pull.get("merged_at")
            and head["sha"] == args.event_head
            and side_repo(head) == side_repo(base) == args.repository
            and base["ref"] == args.default
        ):
            return
        branches = [
            b
            for b in branches
            if b["name"] == head["ref"] and b["commit"]["sha"] == args.event_head
        ]
        merged = [pull]
    else:
        merged = pages(f"{root}/pulls?state=closed&per_page=100")

    for branch in branches:
        reason = proof(branch, args.repository, args.default, base_sha, opened, merged, ancestor)
        if reason is None:
            continue
        name, tip = branch["name"], branch["commit"]["sha"]
        print(
            json.dumps(
                {"candidate": name, "expected_head": tip, "proof": reason, "apply": args.apply}
            ),
            flush=True,
        )
        if args.apply:
            # Refresh protection and open-head/base checks. Lease is still required:
            # a second GET alone cannot close a race with a later ref update.
            current = json.loads(
                subprocess.check_output(
                    ["gh", "api", f"{root}/branches/{quote(name, safe='')}"], text=True
                )
            )
            if current.get("protected") is not False or current["commit"]["sha"] != tip:
                continue
            if has_open_pr(name, args.repository, pages(f"{root}/pulls?state=open&per_page=100")):
                continue
            delete_tip(name, tip)


if __name__ == "__main__":
    main()
