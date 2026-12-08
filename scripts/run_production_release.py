#!/usr/bin/env python3
"""Run the one canonical production lifecycle used by GitHub Actions and operators."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from clash_relay.errors import ClashRelayError, ValidationError
from clash_relay.production_diagnostics import safe_failure_diagnostic
from clash_relay.production_event_audit import (
    audit_production_event_result,
    audit_production_preflight_result,
)
from clash_relay.production_failure_metrics import persist_failure_diagnostic
from clash_relay.production_lifecycle import ProductionLifecyclePaths, ProductionPipeline
from clash_relay.production_lifecycle_result import ProductionLifecycleResult
from clash_relay.production_preflight import ProductionPreflightPipeline
from clash_relay.publication_decision import resolve_publication_decision
from clash_relay.recovery_evidence import append_recovery_evidence, recovery_evidence


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the one canonical clash-relay production lifecycle."
    )
    parser.add_argument("--root", type=Path, default=Path("."))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--publish", action="store_true", dest="publish")
    mode.add_argument("--dry-run", action="store_false", dest="publish")
    mode.add_argument("--production-preflight", action="store_true", dest="production_preflight")
    parser.set_defaults(publish=None, production_preflight=False)
    parser.add_argument("--event-name")
    parser.add_argument("--manual-publish")
    parser.add_argument("--schedule-publish")
    parser.add_argument("--workers", type=int, default=12)
    return parser


def _enforce_validated_ci_sha(*, publish: bool) -> None:
    if not publish or os.environ.get("GITHUB_ACTIONS", "").lower() != "true":
        return
    github_sha = os.environ.get("GITHUB_SHA", "").strip()
    validated_sha = os.environ.get("CLASH_RELAY_VALIDATED_SHA", "").strip()
    if not github_sha or not validated_sha or github_sha != validated_sha:
        raise ValidationError("CI publication requires the exact validated commit SHA")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    publish = False
    try:
        preflight = bool(args.production_preflight)
        decision = resolve_publication_decision(
            explicit_publish=False if preflight else args.publish,
            event_name=None
            if preflight
            else args.event_name or os.environ.get("GITHUB_EVENT_NAME"),
            manual_publish=(
                None
                if preflight
                else args.manual_publish
                if args.manual_publish is not None
                else os.environ.get("CLASH_RELAY_MANUAL_PUBLISH")
            ),
            scheduled_publish=(
                None
                if preflight
                else args.schedule_publish
                if args.schedule_publish is not None
                else os.environ.get("CLASH_RELAY_SCHEDULE_PUBLISH")
            ),
        )
        publish = decision.should_publish
        _enforce_validated_ci_sha(publish=publish or preflight)
        if preflight and os.environ.get("GITHUB_ACTIONS", "").lower() == "true":
            if (
                os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch"
                or os.environ.get("GITHUB_REF") != "refs/heads/main"
                or os.environ.get("CLASH_RELAY_MANUAL_PUBLISH", "").lower() == "true"
            ):
                raise ValidationError("CI preflight requires a read-only manual dispatch on main")
            if not os.environ.get("CLOUDFLARE_API_TOKEN", "").strip():
                raise ValidationError("CI preflight requires the dedicated KV read token")
        pipeline = (
            ProductionPreflightPipeline(
                ProductionLifecyclePaths.canonical(args.root),
                workers=args.workers,
            )
            if preflight
            else ProductionPipeline(
                ProductionLifecyclePaths.canonical(args.root),
                publish=publish,
                workers=args.workers,
            )
        )
        result = ProductionLifecycleResult.from_pipeline(pipeline)
        if preflight:
            audit_production_preflight_result(result)
        else:
            audit_production_event_result(result, decision)
        print(json.dumps(result.as_dict(), ensure_ascii=False, sort_keys=True))
        return 0
    except (OSError, ClashRelayError) as exc:
        diagnostic = safe_failure_diagnostic(exc)
        evidence = recovery_evidence(diagnostic)
        if evidence is not None:
            diagnostic["recovery_evidence"] = evidence
            append_recovery_evidence(evidence, os.environ.get("GITHUB_STEP_SUMMARY"))
        if publish:
            persist_failure_diagnostic(root=args.root, diagnostic=diagnostic, env=os.environ)
        print(json.dumps(diagnostic, ensure_ascii=False, sort_keys=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
