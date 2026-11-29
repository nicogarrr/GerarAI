"""Validacion de los contratos de app/llm/contracts.py: cada rama de rechazo.

Puro y hermetico: construye objetos invalidos y comprueba que el contrato
falla en el constructor, no despues en el adaptador.
"""

from __future__ import annotations

import pytest

from app.llm.contracts import (
    LLMRequest,
    LLMResponse,
    Message,
    ResponseFormat,
    ToolCall,
    ToolDefinition,
    Usage,
)

USER = Message(role="user", content="hola")
TOOL = ToolDefinition(name="buscar", description="d", parameters={})


def _resp(**kw) -> LLMResponse:
    return LLMResponse(
        message=Message(role="assistant", content="ok"),
        usage=Usage(),
        model="m",
        provider="p",
        **kw,
    )


def test_message_rejections():
    with pytest.raises(ValueError, match="Unsupported message role"):
        Message(role="robot", content="x")
    with pytest.raises(ValueError, match="must be a string"):
        Message(role="user", content=5)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="non-empty"):
        Message(role="user", content="  ")
    with pytest.raises(TypeError, match="ToolCall instances"):
        Message(role="assistant", content="", tool_calls=("x",))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="Only assistant"):
        Message(role="user", content="x", tool_calls=(ToolCall(id="1", name="n"),))
    with pytest.raises(ValueError, match="require tool_call_id"):
        Message(role="tool", content="r")
    with pytest.raises(ValueError, match="Only tool messages"):
        Message(role="user", content="x", tool_call_id="1")


def test_assistant_message_may_be_empty_when_it_carries_tool_calls():
    msg = Message(role="assistant", content="", tool_calls=(ToolCall(id="1", name="n"),))
    assert msg.tool_calls[0].name == "n"


def test_tool_definition_rejections():
    with pytest.raises(ValueError, match="non-empty"):
        ToolDefinition(name=" ", description="d")
    with pytest.raises(ValueError, match="description"):
        ToolDefinition(name="n", description=3)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="mapping"):
        ToolDefinition(name="n", description="d", parameters=[])  # type: ignore[arg-type]


def test_tool_call_rejections_and_defaults():
    with pytest.raises(ValueError, match="non-empty"):
        ToolCall(id="1", name="")
    with pytest.raises(TypeError, match="JSON object"):
        ToolCall(id="1", name="n", arguments="{}")  # type: ignore[arg-type]
    assert ToolCall(id="", name=" n ").id == "call_n"


def test_response_format_rejections():
    with pytest.raises(ValueError, match="json_object"):
        ResponseFormat(type="xml")
    with pytest.raises(ValueError, match="schema is required"):
        ResponseFormat(type="json_schema")
    assert ResponseFormat.json_schema({"type": "object"}).type == "json_schema"


@pytest.mark.parametrize(
    "kwargs,error,match",
    [
        ({"messages": ()}, ValueError, "At least one"),
        ({"messages": ("x",)}, TypeError, "Message instances"),
        ({"messages": (USER,), "temperature": 3}, ValueError, "temperature"),
        ({"messages": (USER,), "max_tokens": 0}, ValueError, "max_tokens"),
        ({"messages": (USER,), "reasoning_effort": 1}, TypeError, "string"),
        ({"messages": (USER,), "reasoning_effort": " "}, ValueError, "non-empty"),
        ({"messages": (USER,), "materiality_score": 11}, ValueError, "materiality"),
        ({"messages": (USER,), "portfolio_weight": 2}, ValueError, "portfolio_weight"),
        ({"messages": (USER,), "tools": ("x",)}, TypeError, "ToolDefinition"),
        ({"messages": (USER,), "tools": (TOOL, TOOL)}, ValueError, "unique"),
        ({"messages": (USER,), "tool_choice": "auto"}, ValueError, "requires at least one"),
        ({"messages": (USER,), "tools": (TOOL,), "tool_choice": "siempre"}, ValueError, "tool_choice must be"),
        ({"messages": (USER,), "tools": (TOOL,), "tool_choice": 3}, TypeError, "string or a mapping"),
        (
            {"messages": (USER,), "tools": (TOOL,), "tool_choice": {"function": {"name": "otra"}}},
            ValueError,
            "not in tools",
        ),
    ],
)
def test_request_rejections(kwargs, error, match):
    with pytest.raises(error, match=match):
        LLMRequest(**kwargs)


def test_request_accepts_named_tool_choice_in_both_shapes():
    for choice in ({"function": {"name": "buscar"}}, {"name": "buscar"}):
        assert LLMRequest(messages=(USER,), tools=(TOOL,), tool_choice=choice).tool_choice == choice


def test_tool_result_flow_is_validated():
    call = ToolCall(id="c1", name="buscar")
    asking = Message(role="assistant", content="", tool_calls=(call,))
    answer = Message(role="tool", content="r", tool_call_id="c1")
    LLMRequest(messages=(USER, asking, answer), tools=(TOOL,))
    with pytest.raises(ValueError, match="Orphan or repeated"):
        LLMRequest(messages=(USER, answer))
    with pytest.raises(ValueError, match="Missing tool results before"):
        LLMRequest(messages=(asking, USER), tools=(TOOL,))
    with pytest.raises(ValueError, match="Repeated tool call ID"):
        LLMRequest(
            messages=(asking, answer, Message(role="assistant", content="", tool_calls=(call,)), answer),
            tools=(TOOL,),
        )
    with pytest.raises(ValueError, match="Missing tool results"):
        LLMRequest(messages=(USER, asking), tools=(TOOL,))


def test_usage_cannot_be_negative():
    with pytest.raises(ValueError, match="negative"):
        Usage(cache_write_tokens=-1)


def test_response_normalises_collections_and_warnings_mark_degraded():
    response = _resp(warnings=["aviso"], fallback_trail=["a:b:E"], tool_calls=[ToolCall(id="1", name="n")])
    assert response.degraded is True
    assert response.warnings == ("aviso",)
    assert response.fallback_trail == ("a:b:E",)
    assert isinstance(response.tool_calls, tuple)
    with pytest.raises(TypeError, match="ToolCall instances"):
        _resp(tool_calls=["x"])
