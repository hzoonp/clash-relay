from __future__ import annotations

from typing import Any, cast

import pytest

from clash_relay.errors import CandidateValidationStageError, PublicationError, ValidationError
from clash_relay.production_diagnostics import safe_failure_diagnostic
from clash_relay.production_release_stage import (
    ReleaseCandidateStagePaths,
    run_release_candidate_stage,
)


def _paths(tmp_path) -> ReleaseCandidateStagePaths:
    return ReleaseCandidateStagePaths(
        candidate=tmp_path / "config.yaml",
        qualification=tmp_path / "qualification.json",
        baseline=tmp_path / "baseline.yaml",
        baseline_report=tmp_path / "baseline.json",
        guard_policy=tmp_path / "promotion-guard.yaml",
        guard_report=tmp_path / "promotion-guard.json",
        guard_markdown=tmp_path / "promotion-guard.md",
        mihomo_manifest=tmp_path / "mihomo-versions.json",
        mihomo_work_dir=tmp_path / "mihomo-validation",
        matrix_report=tmp_path / "mihomo-matrix.json",
        release_report=tmp_path / "release.json",
    )


def _project() -> Any:
    return cast(Any, object())


def test_production_preflight_reads_live_baseline_and_runs_all_gates_without_publish(
    monkeypatch, tmp_path
) -> None:
    calls: list[str] = []
    paths = _paths(tmp_path)

    def fetch(**kwargs):
        calls.append("baseline")
        assert kwargs["allow_missing"] is False
        assert kwargs["output"] == paths.baseline
        return {"status": "fetched", "sha256": "baseline"}

    def guard(**kwargs):
        calls.append("guard")
        assert kwargs["baseline_path"] == paths.baseline
        return {"status": "passed"}

    def matrix(**kwargs):
        calls.append("matrix")
        return {"status": "passed", "validated_cores": ["v1.19.29", "v1.19.30"]}

    def publish(**kwargs):
        calls.append("publish")
        raise AssertionError("production preflight must never publish")

    monkeypatch.setattr(
        "clash_relay.production_release_stage.fetch_current_production_config", fetch
    )
    monkeypatch.setattr("clash_relay.production_release_stage.run_promotion_guard", guard)
    monkeypatch.setattr("clash_relay.production_release_stage.validate_mihomo_matrix", matrix)
    monkeypatch.setattr("clash_relay.production_release_stage.publish_production_release", publish)

    result = run_release_candidate_stage(
        project=_project(),
        publish=False,
        preflight=True,
        primary_binary=tmp_path / "mihomo",
        paths=paths,
        env={},
    )

    assert calls == ["baseline", "guard", "matrix"]
    assert result.promotion["status"] == "passed"
    assert result.matrix["status"] == "passed"
    assert result.release is None
    assert not paths.release_report.exists()


def test_publish_and_production_preflight_cannot_be_enabled_together(tmp_path) -> None:
    with pytest.raises(ValidationError, match="mutually exclusive"):
        run_release_candidate_stage(
            project=_project(),
            publish=True,
            preflight=True,
            primary_binary=tmp_path / "mihomo",
            paths=_paths(tmp_path),
            env={},
        )


@pytest.mark.parametrize("preflight", [False, True])
def test_baseline_transport_failure_stops_before_write(monkeypatch, tmp_path, preflight):
    def fail_read(**_kwargs):
        raise PublicationError("private fixture detail")

    def forbid(**_kwargs):
        pytest.fail("a baseline failure must stop the guard, validation, and writes")

    module = "clash_relay.production_release_stage"
    monkeypatch.setattr(f"{module}.fetch_current_production_config", fail_read)
    for operation in (
        "run_promotion_guard",
        "validate_mihomo_matrix",
        "publish_production_release",
    ):
        monkeypatch.setattr(f"{module}.{operation}", forbid)
    with pytest.raises(CandidateValidationStageError) as exc:
        run_release_candidate_stage(
            project=_project(),
            publish=not preflight,
            preflight=preflight,
            primary_binary=tmp_path / "unused",
            paths=_paths(tmp_path),
            env={},
        )
    assert safe_failure_diagnostic(exc.value) == {
        "status": "failed",
        "category": "candidate_validation",
        "validation_stage": "release_baseline",
    }
