from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from clash_relay.recovery_evidence import append_recovery_evidence, recovery_evidence


def _runner():
    spec = importlib.util.spec_from_file_location(
        "release_runner_for_test", Path("scripts/run_production_release.py")
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("change", "value"),
    [
        ("GITHUB_EVENT_NAME", "push"),
        ("GITHUB_REF", "refs/heads/topic"),
        ("CLASH_RELAY_VALIDATED_SHA", "different"),
        ("CLOUDFLARE_API_TOKEN", ""),
        ("CLASH_RELAY_MANUAL_PUBLISH", "true"),
    ],
)
def test_preflight_invalid_invocation_never_reaches_pipeline_or_writer(
    monkeypatch, change, value, tmp_path
):
    module = _runner()
    for name, setting in {
        "GITHUB_ACTIONS": "true",
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_SHA": "same",
        "CLASH_RELAY_VALIDATED_SHA": "same",
        "CLOUDFLARE_API_TOKEN": "fictional-read-only",
        "CLASH_RELAY_MANUAL_PUBLISH": "false",
    }.items():
        monkeypatch.setenv(name, setting)
    monkeypatch.setenv(change, value)

    def forbidden(*_args, **_kwargs):
        pytest.fail("invalid invocation attempted a pipeline or remote write")

    for attr in ("ProductionPipeline", "ProductionPreflightPipeline", "persist_failure_diagnostic"):
        monkeypatch.setattr(module, attr, forbidden)
    assert module.main(["--production-preflight", "--root", str(tmp_path)]) == 2


def test_unknown_commit_summary_only_retains_static_fields_and_hashes(tmp_path):
    secret = "private-fixture-string"
    document = {
        "category": "cloudflare_commit_unknown",
        "recovery_status": "preserved",
        "candidate_release_id": "f" * 64,
        "previous_release_id": secret,
        "untrusted_extra": secret,
    }
    evidence = recovery_evidence(document)
    assert evidence and evidence["recovery_scope"] == "runner_local_only"
    assert evidence["baseline_known"] is False
    assert evidence["checkpoint"] == "activation_baseline_unconfirmed"
    assert evidence["previous_sha256"] is None
    path = tmp_path / "summary"
    append_recovery_evidence(evidence, str(path))
    text = path.read_text()
    assert secret not in text and "f" * 64 in text
    assert json.loads(text.split("```json\n")[1].split("\n```")[0]) == evidence
    # Reading this summary on another runner requires no local candidate bytes.
    assert not list(tmp_path.glob("*.yaml"))
    document.update(recovery_status="committed", previous_release_id=None)
    verified = recovery_evidence(document)
    assert verified and verified["baseline_known"] is True
    assert verified["recovery_scope"] == "remote_commit_verified"
    assert recovery_evidence({"category": secret}) is None
