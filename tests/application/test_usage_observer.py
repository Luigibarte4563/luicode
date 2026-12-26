import pytest

from luicode.application.usage.observer import UsageObserver
from luicode.application.usage.record import RequestOutcome
from luicode.application.usage.sink import create_memory_sink


def _sse(event: str, data: dict) -> str:
    import json

    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@pytest.mark.asyncio
@pytest.mark.tier1
async def test_usage_observer_captures_input_tokens_from_message_start() -> None:
    sink = create_memory_sink()
    observer = UsageObserver(
        sink=sink,
        request_id="req-1",
        agent="claude-code",
        gateway_model="test/model",
        provider_id="p",
        provider_model="m",
        wire_api="anthropic",
        estimated_input_tokens=123,
        fallback_path=("p",),
        attempt_count=1,
    )

    async def stream():
        yield _sse(
            "message",
            {"type": "message_start", "message": {"usage": {"input_tokens": 42}}},
        )
        yield _sse(
            "message",
            {
                "type": "content_block_delta",
                "delta": {"type": "text_delta", "text": "hi"},
            },
        )
        yield _sse("message", {"type": "message_delta", "usage": {"output_tokens": 7}})
        yield _sse("message", {"type": "message_stop"})

    chunks = [chunk async for chunk in observer.observe(stream())]
    assert len(chunks) == 4
    await sink.flush()

    records = sink.snapshot_requests()
    assert len(records) == 1
    record = records[0]
    assert record.input_tokens == 42
    assert record.output_tokens == 7
    assert record.estimated_input_tokens == 123
    assert record.outcome == RequestOutcome.SUCCESS
    await sink.close()
