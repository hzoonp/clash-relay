from __future__ import annotations

from clash_relay.builder import _empty_subscription_failure_reason
from clash_relay.subscription_parser import ParsedSubscription


def test_empty_subscription_failure_reason_distinguishes_cases() -> None:
    empty = ParsedSubscription(proxies=(), skipped_items=0)
    unsupported = ParsedSubscription(
        proxies=(),
        skipped_items=2,
        skipped_reason_counts=(("unsupported_type", 2),),
    )
    mixed = ParsedSubscription(
        proxies=(),
        skipped_items=2,
        skipped_reason_counts=(
            ("invalid_port", 1),
            ("unsupported_type", 1),
        ),
    )

    assert _empty_subscription_failure_reason(empty) == "empty_subscription"
    assert _empty_subscription_failure_reason(unsupported) == "all_unsupported_types"
    assert _empty_subscription_failure_reason(mixed) == "mixed_invalid_proxies"


def test_all_declared_empty_reasons_survive_public_report_and_private_values_do_not():
    from clash_relay.source_admission import (
        EMPTY_REASON_BY_INVALID_REASON,
        sanitize_source_admission_report,
    )

    reasons = list(EMPTY_REASON_BY_INVALID_REASON.values())
    rows = [{"id": "fixture", "status": "failed", "failure_reason": reason} for reason in reasons]
    rows += [
        {
            "id": "fixture",
            "status": ["PRIVATE_SENTINEL"],
            "failure_reason": ["PRIVATE_SENTINEL"],
            "nodes": "PRIVATE_SENTINEL",
            "error": "PRIVATE_SENTINEL",
            "max_node_multiplier": "PRIVATE_SENTINEL",
        },
        {"id": "https://PRIVATE_SENTINEL.invalid/url", "status": "failed"},
    ]
    safe = sanitize_source_admission_report(
        {"subscriptions": rows, "usable_nodes": "PRIVATE_SENTINEL"}
    )
    assert [row.get("failure_reason") for row in safe["subscriptions"]] == [*reasons, None]
    assert safe["subscriptions"][-1] == {"id": "fixture"}
    assert safe["usable_nodes"] is None
    assert "PRIVATE_SENTINEL" not in repr(safe)
