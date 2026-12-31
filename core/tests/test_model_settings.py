from agent_platform import service
from agent_platform.config import Settings


def test_the_default_output_budget_reaches_the_model(monkeypatch):
    monkeypatch.delenv("AGENT_MAX_OUTPUT_TOKENS", raising=False)
    seen = {}
    monkeypatch.setattr(service, "init_chat_model", lambda spec, **kw: seen.update(kw))
    monkeypatch.setenv("GROQ_API_KEY", "not-a-real-key")
    agent = object.__new__(service.ChatService)
    agent.s = Settings(_env_file=None)
    agent._build("groq:openai/gpt-oss-20b")
    assert seen["max_tokens"] == 2048