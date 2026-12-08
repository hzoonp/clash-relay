"""Allowlisted source-admission diagnostics for private and public reports."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from .runtime_names import valid_source_id

EMPTY_REASON_BY_INVALID_REASON = {
    "invalid_entry": "all_invalid_entries",
    "invalid_fields": "all_invalid_fields",
    "yaml_control_characters": "all_yaml_control_characters",
    "invalid_name": "all_invalid_names",
    "missing_type": "all_missing_types",
    "unsupported_type": "all_unsupported_types",
    "invalid_server": "all_invalid_servers",
    "invalid_port": "all_invalid_ports",
    "private_host": "all_private_hosts",
    "missing_required_field": "all_missing_required_fields",
    "malformed_options": "all_malformed_options",
    "unsupported_values": "all_unsupported_values",
    "unknown_uri_scheme": "all_unknown_uri_schemes",
    "malformed_uri": "all_malformed_uris",
    "garbage_uri_line": "all_garbage_uri_lines",
    "invalid_auth": "all_invalid_auth",
    "unsupported_uri_parameter": "all_unsupported_uri_parameters",
    "other_invalid": "all_other_invalid",
}

_SAFE_SOURCE_FAILURE_CATEGORIES = frozenset(
    {
        "subscription_fetch",
        "subscription_admission",
        "subscription_parse",
        "io_failure",
    }
)
_SAFE_EMPTY_PAYLOAD_SHAPES = frozenset(
    {
        "empty_text",
        "yaml_empty_list",
        "yaml_empty_proxies",
        "remote_provider_only",
        "yaml_empty_inventory",
    }
)
_SAFE_SOURCE_FAILURE_REASONS = frozenset(
    {
        "http_error",
        "tls_error",
        "timeout",
        "dns_error",
        "invalid_url",
        "destination_rejected",
        "size_limit",
        "payload_encoding",
        "io_error",
        "transport_error",
        "unsafe_payload",
        "no_usable_proxies",
        "parse_error",
        "invalid_value",
        "empty_subscription",
        "mixed_invalid_proxies",
        *EMPTY_REASON_BY_INVALID_REASON.values(),
        "http_unauthorized",
        "http_forbidden",
        "http_rate_limited",
        "http_client_error",
        "http_server_error",
    }
)


def http_failure_reason(code: int) -> str:
    """Classify only the response status; never read HTTP reason, body, or URL."""
    if code == 401:
        return "http_unauthorized"
    if code == 403:
        return "http_forbidden"
    if code == 429:
        return "http_rate_limited"
    if 400 <= code < 500:
        return "http_client_error"
    if 500 <= code < 600:
        return "http_server_error"
    return "http_error"


_ROW_COUNTS = (
    "input_nodes",
    "parsed_valid_nodes",
    "skipped_invalid_nodes",
    "post_name_filter_nodes",
    "filtered_by_name",
    "post_multiplier_filter_nodes",
    "filtered_over_multiplier",
    "post_dedup_nodes",
    "nodes",
)
_TOTALS = (
    "successful_subscriptions",
    "parsed_nodes",
    "usable_nodes",
    "name_filtered_nodes",
    "multiplier_filtered_nodes",
)


def _count(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None


def sanitize_source_admission_report(report: Mapping[str, Any]) -> dict[str, Any] | None:
    subscriptions = report.get("subscriptions")
    if not isinstance(subscriptions, list):
        return None
    safe_rows: list[dict[str, Any]] = []
    for row in subscriptions:
        if not isinstance(row, Mapping) or not valid_source_id(row.get("id")):
            continue
        safe_row: dict[str, Any] = {"id": row["id"]}
        for key, allowed in (
            ("status", {"ok", "failed"}),
            ("failure_category", _SAFE_SOURCE_FAILURE_CATEGORIES),
            ("failure_reason", _SAFE_SOURCE_FAILURE_REASONS),
            ("empty_payload_shape", _SAFE_EMPTY_PAYLOAD_SHAPES),
        ):
            value = row.get(key)
            if isinstance(value, str) and value in allowed:
                safe_row[key] = value
        for key in _ROW_COUNTS:
            if (count := _count(row.get(key))) is not None:
                safe_row[key] = count
        multiplier = row.get("max_node_multiplier")
        if (type(multiplier) is int and multiplier >= 0) or (
            type(multiplier) is float and math.isfinite(multiplier) and multiplier >= 0
        ):
            safe_row["max_node_multiplier"] = multiplier
        safe_rows.append(safe_row)
    return {**{key: _count(report.get(key)) for key in _TOTALS}, "subscriptions": safe_rows}
