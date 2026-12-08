"""Allowlisted, cross-run reconciliation hints; never store private configuration."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


def _digest(value: object) -> str | None:
    return value if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) else None


def recovery_evidence(diagnostic: dict[str, Any]) -> dict[str, Any] | None:
    """Use only validated digests and fixed enums from a classified failure."""

    if diagnostic.get("category") != "cloudflare_commit_unknown":
        return None
    raw_previous = diagnostic.get("previous_release_id")
    previous = _digest(raw_previous)
    known = "previous_release_id" in diagnostic and (raw_previous is None or previous is not None)
    status = diagnostic.get("recovery_status")
    scope = (
        {
            "committed": "remote_commit_verified",
            "preserved": "runner_local_only",
            "candidate_missing": "candidate_missing",
            "preservation_failed": "local_preservation_failed",
        }.get(status, "unverified")
        if isinstance(status, str)
        else "unverified"
    )
    return {
        "version": 1,
        "checkpoint": "activation_baseline_captured"
        if known
        else "activation_baseline_unconfirmed",
        "recovery_scope": scope,
        "baseline_known": known,
        "candidate_sha256": _digest(diagnostic.get("candidate_release_id")),
        "previous_sha256": previous,
    }


def append_recovery_evidence(evidence: dict[str, Any], summary_path: str | None) -> None:
    """The run log also contains these fields if writing the step summary fails."""

    if not summary_path:
        return
    try:
        with Path(summary_path).open("a", encoding="utf-8") as handle:
            handle.write("\n### Release reconciliation evidence\n\n```json\n")
            handle.write(json.dumps(evidence, sort_keys=True))
            handle.write("\n```\n")
    except OSError:
        # Secondary reporting must not obscure the original transaction failure.
        pass
