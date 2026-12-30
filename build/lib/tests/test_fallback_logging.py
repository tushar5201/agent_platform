"""When models fail, every failure is logged: a bad first model is not hidden by a bad fallback."""
import logging
from types import SimpleNamespace

import pytest
from conftest import ScriptedModel, gw_headers, parse_sse
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langgraph.errors import GraphBubbleUp

from agent_platform.fallback import LoggingModelFallbackMiddleware, model_name


def failing(kind: str, message: str):
    class Failing(BaseChatModel):
        @property
        def _llm_type(self):
            return kind

        def bind_tools(self, tools, **kw):
            return self

        def _generate(self, *a, **kw):
            raise RuntimeError(message)

    return Failing()


def ask(tmp_path, model, fallbacks):
    from fastapi.testclient import TestClient

    from agent_platform.api import create_app
    from agent_platform.config import Settings

    s = Settings(internal_key="test-key", data_dir=str(tmp_path), mcp_servers_file="none.json")
    with TestClient(create_app(s, model=model, fallbacks=fallbacks)) as c:
        body = {"conversation_id": "c1", "message": "hi"}
        r = c.post("/v1/chat", headers=gw_headers(), json=body)
    return parse_sse(r.text)


def failures(caplog):
    return [r.getMessage() for r in caplog.records if "model call failed" in r.getMessage()]


def test_every_failure_in_the_chain_is_logged_with_its_model_and_reason(tmp_path, caplog):
    caplog.set_level(logging.WARNING, logger="agent_platform")
    events = ask(tmp_path, failing("primary-model", "404 Not Found: no such model"),
                 [failing("backup-model", "404 llama does not exist")])
    assert any(name == "error" for name, _ in events)       # the user still gets a safe error
    lines = failures(caplog)
    assert len(lines) == 2
    assert "model=primary-model" in lines[0] and "404 Not Found: no such model" in lines[0]
    assert "model=backup-model" in lines[1] and "llama does not exist" in lines[1]
    assert all("RuntimeError" in line for line in lines)


def test_when_the_backup_works_only_the_failed_primary_is_logged(tmp_path, caplog):
    caplog.set_level(logging.WARNING, logger="agent_platform")
    backup = ScriptedModel(script=[AIMessage(content="from backup")], seen=[])
    events = ask(tmp_path, failing("primary-model", "429 rate limited"), [backup])
    assert ("token", {"text": "from backup"}) in events
    lines = failures(caplog)
    assert len(lines) == 1 and "model=primary-model" in lines[0] and "429 rate limited" in lines[0]


def test_nothing_is_logged_when_the_first_model_works(tmp_path, caplog):
    caplog.set_level(logging.WARNING, logger="agent_platform")
    ok = ScriptedModel(script=[AIMessage(content="fine")], seen=[])
    assert ("token", {"text": "fine"}) in ask(tmp_path, ok, [])
    assert failures(caplog) == []


def test_a_key_in_the_error_text_is_hidden_and_long_text_is_cut(tmp_path, caplog):
    caplog.set_level(logging.WARNING, logger="agent_platform")
    secret = "nvapi-abcdefghijklmnopqrstuvwxyz0123456789"
    backup = ScriptedModel(script=[AIMessage(content="ok")], seen=[])
    ask(tmp_path, failing("primary-model", f"bad key {secret}\n" + "word " * 200), [backup])
    line = failures(caplog)[0]
    assert secret not in line and "\n" not in line
    assert "word word" in line            # the text is there ...
    assert len(line) < 400                # ... but cut short (it was 1000 characters)


def test_a_langgraph_control_signal_is_not_logged_as_a_failure(caplog):
    caplog.set_level(logging.WARNING, logger="agent_platform")
    mw = LoggingModelFallbackMiddleware(failing("backup-model", "x"))

    async def handler(req):
        raise GraphBubbleUp()

    import asyncio
    with pytest.raises(GraphBubbleUp):
        asyncio.run(mw.awrap_model_call(SimpleNamespace(model=failing("m", "x")), handler))
    assert failures(caplog) == []


def test_model_name_prefers_the_provider_model_id():
    assert model_name(SimpleNamespace(model_name="llama-x", model="other")) == "llama-x"
    assert model_name(SimpleNamespace(model="nvidia/nemotron")) == "nvidia/nemotron"
    assert model_name(failing("kind-x", "e")) == "kind-x"
    assert model_name(object()) == "object"