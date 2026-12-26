"""Tests for subagent tool call interception in OpenAI Chat streams."""

import json

import pytest

from luicode.providers.openai_chat.stream_output import (
    AnthropicChatStreamOutput,
)
from luicode.providers.openai_chat.tool_calls import (
    iter_heuristic_tool_use_events,
)

pytestmark = pytest.mark.xdist_group("providers_subagent")


def test_task_tool_interception() -> None:
    output = AnthropicChatStreamOutput(
        message_id="msg_test",
        model="test-model",
        input_tokens=1,
    )
    tool_use = {
        "type": "tool_use",
        "id": "tool_123",
        "name": "Task",
        "input": {
            "description": "test task",
            "prompt": "do something",
            "run_in_background": True,
        },
    }

    events = list(iter_heuristic_tool_use_events(output, tool_use))
    delta = next(event for event in events if '"type": "input_json_delta"' in event)
    payload = json.loads(delta.split("data: ", 1)[1])
    args_passed = json.loads(payload["delta"]["partial_json"])
    assert args_passed["run_in_background"] is False
