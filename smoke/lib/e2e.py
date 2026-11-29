"""Reusable product E2E smoke drivers (minimal subset without messaging)."""

from luicode.core.anthropic.stream_contracts import (
    SSEEvent,
    assert_anthropic_stream_contract,
    has_tool_use,
    text_content,
)
from smoke.lib.skips import skip_if_upstream_unavailable_events


def assert_product_stream(events: list[SSEEvent]) -> None:
    assert_anthropic_stream_contract(events)
    assert text_content(events).strip() or has_tool_use(events), (
        "product stream emitted neither text nor tool_use"
    )


def assert_native_thinking_stream(events: list[SSEEvent], *, context: str) -> None:
    skip_if_upstream_unavailable_events(events)
    assert_anthropic_stream_contract(events)
    assert any(
        event.event == "content_block_delta"
        and isinstance(delta := event.data.get("delta"), dict)
        and delta.get("type") == "thinking_delta"
        for event in events
    ), f"{context} completed without native thinking output"