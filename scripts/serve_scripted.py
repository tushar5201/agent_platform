"""Serve the REAL agent API with a SCRIPTED model, so other services can run end-to-end tests
without an LLM key.

Everything except the model is the real code: MCP tool loading, guardrails, memory, streaming
and the gateway auth headers.

Script file: a JSON list of turns, used in order (the last one repeats):
  {"tool": "trading_get_pnl_summary", "args": {}}   -> the "model" calls that tool
  {"text": "Here is your P&L."}                     -> the "model" answers

Usage:
  python scripts/serve_scripted.py --port 8800 --mcp-servers servers.json --script script.json \
      --seen seen.jsonl      (AGENT_INTERNAL_KEY must be set in the environment)

Every model call appends one line to --seen: the last message the model was shown. That is how a
test can prove what the model could (and could not) see.
"""
import argparse
import json
import os
from typing import Any

import uvicorn
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from agent_platform.api import create_app
from agent_platform.config import Settings
from agent_platform.guardrails import text_of


class ScriptedModel(BaseChatModel):
    turns: list[dict[str, Any]]
    seen_path: str | None = None
    i: int = 0

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        if self.seen_path:
            last = messages[-1]
            with open(self.seen_path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"type": last.type, "content": text_of(last.content)}) + "\n")
        turn = self.turns[min(self.i, len(self.turns) - 1)]
        self.i += 1
        if "tool" in turn:
            call = {"name": turn["tool"], "args": turn.get("args", {}), "id": f"call_{self.i}"}
            msg = AIMessage(content="", tool_calls=[call])
        else:
            msg = AIMessage(content=turn["text"])
        return ChatResult(generations=[ChatGeneration(message=msg)])


def build_app(*, mcp_servers: str, script: str, data_dir: str, seen: str | None = None,
              internal_key: str | None = None):
    turns = json.load(open(script, encoding="utf-8"))
    settings = Settings(
        internal_key=internal_key or os.environ["AGENT_INTERNAL_KEY"],
        mcp_servers_file=mcp_servers,
        data_dir=data_dir,
        demo_mode=False,
    )
    return create_app(settings, model=ScriptedModel(turns=turns, seen_path=seen))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--mcp-servers", required=True)
    ap.add_argument("--script", required=True)
    ap.add_argument("--data-dir", default="data/scripted")
    ap.add_argument("--seen")
    a = ap.parse_args()
    app = build_app(mcp_servers=a.mcp_servers, script=a.script, data_dir=a.data_dir, seen=a.seen)
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
