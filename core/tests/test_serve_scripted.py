import importlib.util
import json

from conftest import ROOT, gw_headers, parse_sse
from fastapi.testclient import TestClient


def load():
    path = ROOT / "scripts/serve_scripted.py"
    spec = importlib.util.spec_from_file_location("serve_scripted", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_scripted_server_runs_the_real_pipeline(tmp_path, demo_url):
    servers = tmp_path / "s.json"
    servers.write_text(json.dumps({"servers": {"demo": {
        "url": demo_url, "transport": "streamable_http",
        "headers": {"Authorization": "Bearer {user_token}"}}}}))
    script = tmp_path / "script.json"
    script.write_text(json.dumps([{"tool": "demo_read_note", "args": {"note_id": 3}},
                                  {"text": "Done."}]))
    seen = tmp_path / "seen.jsonl"
    app = load().build_app(
        mcp_servers=str(servers), script=str(script), data_dir=str(tmp_path / "d"),
        seen=str(seen), internal_key="test-key",
    )
    with TestClient(app) as c:
        r = c.post("/v1/chat", json={"message": "read it", "conversation_id": "c1"},
                   headers=gw_headers())
        assert r.status_code == 200
        names = [e for e, _ in parse_sse(r.text)]
        assert names[:2] == ["tool_start", "tool_end"] and names[-1] == "done"
        assert c.post("/v1/chat", json={"message": "x"}, headers={}).status_code == 401  # real auth
    lines = [json.loads(x) for x in seen.read_text().splitlines()]
    assert lines[0]["type"] == "human" and lines[1]["type"] == "tool"
    assert 'trust="untrusted"' in lines[1]["content"]       # real guardrails ran
    assert 'suspicious="true"' in lines[1]["content"]       # note 3 is the injection demo
