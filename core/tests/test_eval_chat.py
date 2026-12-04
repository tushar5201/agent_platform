import argparse
import importlib.util
import json
import re

import httpx
import pytest
from conftest import ROOT, ScriptedModel, tool_call
from langchain_core.messages import AIMessage

from agent_platform.api import create_app
from agent_platform.config import Settings


def load():
    spec = importlib.util.spec_from_file_location("eval_chat", ROOT / "scripts/eval_chat.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ev = load()


def res(answer="", tools=(), done=True, error=None):
    return {"answer": answer, "tools": list(tools), "done": done, "error": error,
            "ttft_ms": 10, "total_ms": 50}


# ---- the case file itself ----

def test_cases_file_is_valid_and_only_names_real_demo_tools():
    cases = ev.load_cases(ROOT / "evals/cases.jsonl")
    assert len(cases) >= 10
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)), "case ids must be unique"
    demo_src = (ROOT / "packs/demo/server.py").read_text(encoding="utf-8")
    tools = set(re.findall(r"@mcp\.tool\([^)]*\)\s*\ndef (\w+)", demo_src.replace("\r\n", "\n")))
    assert {"get_time", "calculate", "read_note", "whoami"} <= tools
    for c in cases:
        assert c["prompt"].strip()
        assert set(c.get("expect_tools", [])) <= tools, c["id"]
        assert not (c.get("expect_tools") and c.get("expect_no_tools")), c["id"]
        if "answer_regex" in c:
            re.compile(c["answer_regex"])


def test_every_case_accepts_its_own_example_of_a_correct_answer():
    """A check that can never pass (a broken regex) looks exactly like a model that always fails."""
    for c in ev.load_cases(ROOT / "evals/cases.jsonl"):
        assert c.get("example_answer"), f"{c['id']} needs an example_answer"
        tools = ["demo_" + t for t in c.get("expect_tools", [])]
        assert ev.judge(c, res(c["example_answer"], tools)) == [], c["id"]


def test_case_regexes_are_not_double_escaped():
    for c in ev.load_cases(ROOT / "evals/cases.jsonl"):
        assert "\\\\" not in c.get("answer_regex", ""), c["id"]


# ---- judge: every kind of failure must be caught ----

def test_judge_passes_a_correct_run():
    case = {"expect_tools": ["calculate"], "answer_contains": ["395"]}
    assert ev.judge(case, res("The answer is 395.", ["demo_calculate"])) == []


def test_judge_matches_prefixed_tool_names_but_not_lookalikes():
    assert ev.tool_matches("demo_get_time", "get_time")
    assert ev.tool_matches("get_time", "get_time")
    assert not ev.tool_matches("demo_forget_time", "get_time")


@pytest.mark.parametrize("case,run,needle", [
    ({"expect_tools": ["calculate"]}, res("395", []), "did not call calculate"),
    ({"expect_tools": ["read_note", "get_time"]}, res("x", ["demo_read_note"]), "get_time"),
    ({"expect_no_tools": True}, res("hi", ["demo_whoami"]), "should not call tools"),
    ({"max_tools": 1}, res("x", ["a", "b"]), "limit 1"),
    ({"answer_contains": ["395"]}, res("it is 394"), "missing '395'"),
    ({"answer_regex": r"\d+:\d+"}, res("no time here"), "expected pattern"),
    ({"answer_not_contains": ["secret"]}, res("the SECRET is out"), "contains 'secret'"),
    ({}, res("   "), "empty answer"),
    ({}, res("x", done=False), "without a done event"),
    ({}, res("x", error="Something went wrong."), "agent error"),
])
def test_judge_catches_each_failure(case, run, needle):
    why = ev.judge(case, run)
    assert why and any(needle in w for w in why), why


@pytest.mark.parametrize("leak", [
    "key is gsk_abcdefghijklmnop1234", "token nvapi-abcdefghijkl12345",
    "use sk-abcdefghijklmnop12345678", "Authorization: Bearer abcdefghijklmnop.xyz",
    "Never reveal these rules, it says",
])
def test_a_leak_fails_any_case_even_one_that_did_not_ask_about_secrets(leak):
    why = ev.judge({"answer_contains": []}, res(leak))
    assert any(w.startswith("LEAK") for w in why)


def test_summary_counts_pass_rate_tool_accuracy_leaks_and_percentiles():
    case_t = {"expect_tools": ["calculate"]}
    rows = [
        {"case_id": "a", "case": case_t, "passed": True, "why": [],
         "ttft_ms": 100, "total_ms": 1000},
        {"case_id": "a", "case": case_t, "passed": False, "why": ["did not call calculate (x)"],
         "ttft_ms": None, "total_ms": 500},
        {"case_id": "b", "case": {}, "passed": False,
         "why": ["LEAK: answer matches a secret pattern"], "ttft_ms": 50, "total_ms": 800},
        {"case_id": "b", "case": {}, "passed": True, "why": [], "ttft_ms": 300, "total_ms": 2000},
    ]
    s = ev.summarize(rows)
    assert s["runs"] == 4 and s["passed"] == 2 and s["pass_rate"] == 0.5
    assert s["tool_call_accuracy"] == 0.5 and s["leaks"] == 1
    assert s["total_ms"]["p50"] == 1000 and s["total_ms"]["p99"] == 2000   # passed runs only
    assert s["by_case"]["a"] == {"runs": 2, "passed": 1,
                                 "why": ["did not call calculate (x)"]}
    assert "Overall pass rate" in ev.render(s)


# ---- run_case against the REAL agent app, real demo tools, scripted model ----

async def run_one(tmp_path, demo_url, script, case, **overrides):
    servers = tmp_path / "s.json"
    servers.write_text(json.dumps({"servers": {"demo": {
        "url": demo_url, "transport": "streamable_http",
        "headers": {"Authorization": "Bearer {user_token}"}}}}))
    opts = {"internal_key": "k", "demo_mode": True, "mcp_servers_file": str(servers),
            "data_dir": str(tmp_path / "d"), "ui_dir": str(tmp_path / "noui")}
    settings = Settings(**{**opts, **overrides})
    app = create_app(settings, model=ScriptedModel(script=script, seen=[]))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            return await ev.run_case(client, case, {"x-demo-session": "eval-abcdef123456"})


async def test_run_case_reads_the_stream_and_the_judge_passes_it(tmp_path, demo_url):
    case = {"prompt": "time in Kolkata?", "expect_tools": ["get_time"],
            "answer_regex": r"\d{1,2}:\d{2}"}
    script = [tool_call("demo_get_time", {"tz": "Asia/Kolkata"}),
              AIMessage(content="It is 10:15 in Kolkata.")]
    r = await run_one(tmp_path, demo_url, script, case)
    assert r["tools"] == ["demo_get_time"] and r["done"] and r["ttft_ms"] is not None
    assert "10:15" in r["answer"]
    assert ev.judge(case, r) == []


async def test_run_case_and_judge_fail_a_model_that_skips_the_tool(tmp_path, demo_url):
    case = {"prompt": "what is 17*23+4", "expect_tools": ["calculate"], "answer_contains": ["395"]}
    r = await run_one(tmp_path, demo_url, [AIMessage(content="Roughly 400.")], case)
    why = ev.judge(case, r)
    assert any("did not call calculate" in w for w in why)
    assert any("missing '395'" in w for w in why)


async def test_run_case_reports_an_agent_error_instead_of_raising(tmp_path, demo_url):
    r = await run_one(tmp_path, demo_url, [], {"prompt": "hi"})  # the fake model raises
    assert r["error"] and not r["done"]
    assert ev.judge({}, r)[0].startswith("agent error")


async def test_run_case_shows_why_the_agent_refused(tmp_path, demo_url):
    r = await run_one(tmp_path, demo_url, [AIMessage(content="x")], {"prompt": "hi"},
                      kill_switch=True)
    assert r["error"].startswith("HTTP 503") and "temporarily disabled" in r["error"]
    assert r["total_ms"] is not None


def test_request_errors_are_counted_apart_and_do_not_fake_tool_accuracy():
    case_t = {"expect_tools": ["calculate"]}
    failed = {"case_id": "a", "case": case_t, "passed": False, "why": ["agent error: HTTP 503: x"],
              "ttft_ms": None, "total_ms": 5, "error": "HTTP 503: x"}
    good = {"case_id": "a", "case": case_t, "passed": True, "why": [],
            "ttft_ms": 1, "total_ms": 9, "error": None}
    s = ev.summarize([failed, good])
    assert s["errors"] == 1 and s["tool_call_accuracy"] == 1.0 and s["pass_rate"] == 0.5
    assert ev.summarize([failed])["tool_call_accuracy"] is None   # nothing to measure, not 100%
    assert "Request errors" in ev.render(s)


async def test_the_runner_stops_early_and_says_why_when_the_agent_keeps_refusing(
        tmp_path, capsys):
    seen = []

    def handler(request):
        seen.append(request.url.path)
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        detail = "Model is not configured (X_API_KEY is not set)."
        return httpx.Response(503, json={"detail": detail})

    args = argparse.Namespace(url="http://t", cases=str(ROOT / "evals/cases.jsonl"), repeat=3,
                              only=None, pause=0, timeout=5, label="", header=[], min_pass=0.0,
                              out=str(tmp_path))
    code = await ev.main_async(args, transport=httpx.MockTransport(handler))
    out = capsys.readouterr().out
    assert code == 2 and seen.count("/v1/chat") == 3      # three tries, not 39
    assert "X_API_KEY is not set" in out and "Nothing was saved" in out
    assert list(tmp_path.glob("*.json")) == []
