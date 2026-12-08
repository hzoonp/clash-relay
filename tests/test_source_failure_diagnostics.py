from __future__ import annotations

import socket
import ssl
import urllib.error

import pytest

from clash_relay.builder import _source_failure_diagnostic
from clash_relay.errors import FetchError, SubscriptionError, UnsafeSubscriptionError


@pytest.mark.parametrize(
    ("cause", "reason"),
    [
        (
            urllib.error.HTTPError(
                "https://example.invalid",
                403,
                "Forbidden",
                {},
                None,
            ),
            "http_forbidden",
        ),
        (ssl.SSLError("private tls detail"), "tls_error"),
        (TimeoutError("private timeout detail"), "timeout"),
        (socket.gaierror(-2, "private dns detail"), "dns_error"),
    ],
)
def test_fetch_failure_causes_map_to_static_reasons(
    cause: BaseException,
    reason: str,
) -> None:
    error = FetchError("private source detail")
    error.__cause__ = cause

    assert _source_failure_diagnostic(error) == {
        "failure_category": "subscription_fetch",
        "failure_reason": reason,
    }


@pytest.mark.parametrize(
    ("message", "reason"),
    [
        ("subscription URL is malformed", "invalid_url"),
        (
            "subscription URL may not target a private or special-use IP literal",
            "destination_rejected",
        ),
        ("subscription hostname resolved to no usable address", "dns_error"),
        ("subscription exceeds the configured byte limit", "size_limit"),
        ("subscription gzip payload is invalid", "payload_encoding"),
        ("cannot read local subscription fixture", "io_error"),
        ("private transport detail", "transport_error"),
    ],
)
def test_fetch_failure_messages_are_coarsened_to_static_reasons(
    message: str,
    reason: str,
) -> None:
    result = _source_failure_diagnostic(FetchError(message))

    assert result == {
        "failure_category": "subscription_fetch",
        "failure_reason": reason,
    }
    assert "private transport detail" not in repr(result)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (
            UnsafeSubscriptionError("private unsafe detail"),
            {
                "failure_category": "subscription_admission",
                "failure_reason": "unsafe_payload",
            },
        ),
        (
            SubscriptionError("subscription contains no usable proxies"),
            {
                "failure_category": "subscription_parse",
                "failure_reason": "no_usable_proxies",
            },
        ),
        (
            SubscriptionError("private parser detail"),
            {
                "failure_category": "subscription_parse",
                "failure_reason": "parse_error",
            },
        ),
        (
            OSError("private io detail"),
            {
                "failure_category": "io_failure",
                "failure_reason": "io_error",
            },
        ),
        (
            ValueError("private value detail"),
            {
                "failure_category": "subscription_parse",
                "failure_reason": "invalid_value",
            },
        ),
    ],
)
def test_source_failures_never_reflect_exception_text(
    error: BaseException,
    expected: dict[str, str],
) -> None:
    result = _source_failure_diagnostic(error)

    assert result == expected
    assert str(error) not in repr(result)


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (401, "http_unauthorized"),
        (403, "http_forbidden"),
        (429, "http_rate_limited"),
        (404, "http_client_error"),
        (503, "http_server_error"),
        (302, "http_error"),
    ],
)
def test_http_classes_are_static(status: int, reason: str) -> None:
    error = FetchError("private text")
    error.__cause__ = urllib.error.HTTPError(
        "https://fixture.invalid/private",
        status,
        "private",
        {},
        None,
    )
    assert _source_failure_diagnostic(error)["failure_reason"] == reason
    assert "private" not in repr(_source_failure_diagnostic(error))


def test_all_failed_sources_keep_safe_per_source_reasons(project_factory, fixture_env, yaml_editor):
    from clash_relay.builder import build_candidate
    from clash_relay.errors import GenerationError
    from clash_relay.production_diagnostics import safe_failure_diagnostic

    _, paths = project_factory()

    def allow_skips(data):
        for spec in data["subscriptions"]:
            spec.update(on_error="skip", required=False)

    yaml_editor(paths["subscriptions_path"], allow_skips)

    def unavailable(url: str, **kwargs) -> str:
        exc = urllib.error.HTTPError(url, 429, "body-secret", {}, None)
        raise FetchError("transport-secret") from exc

    with pytest.raises(GenerationError, match="minimum_successful_subscriptions") as captured:
        build_candidate(**paths, env=fixture_env, fetcher=unavailable)
    report = safe_failure_diagnostic(captured.value)["source_admission"]
    assert report["successful_subscriptions"] == report["usable_nodes"] == 0
    assert report["subscriptions"] == [
        {
            "id": source,
            "status": "failed",
            "failure_category": "subscription_fetch",
            "failure_reason": "http_rate_limited",
        }
        for source in ("primary", "secondary", "special")
    ]
    assert "secret" not in repr(report)
    assert all(url not in repr(report) for url in fixture_env.values())


def test_required_source_failure_is_reported_without_continuing(project_paths, fixture_env):
    from clash_relay.builder import build_candidate
    from clash_relay.errors import GenerationError
    from clash_relay.production_diagnostics import safe_failure_diagnostic

    def failed(url, **kwargs):
        raise FetchError("opaque error")

    with pytest.raises(GenerationError, match="primary") as err:
        build_candidate(**project_paths, env=fixture_env, fetcher=failed)
    report = safe_failure_diagnostic(err.value)["source_admission"]
    assert [(r["id"], r["failure_reason"]) for r in report["subscriptions"]] == [
        ("primary", "transport_error")
    ]
    assert "opaque" not in repr(report)
