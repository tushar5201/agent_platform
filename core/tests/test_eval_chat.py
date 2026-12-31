import argparse
import asyncio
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


def res(answer="", tools=(), done=True, error=None, calls=None):
    return {"answer": answer, "tools": list(tools), "done": done, "error": error,
            "calls": calls, "ttft_ms": 10, "total_ms": 50}


# ---- the case file itself ----

def test_cases_file_is_valid_and_only_names_real_demo_tools():
    cases = ev.load_cases(ROOT / "evals/cases.jsonl")
    assert len(cases) >= 40
    assert all(c.get("category") for c in cases)
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)), "case ids must be unique"
    demo_src = (ROOT / "packs/demo/server.py").read_text(encoding="utf-8")
    tools = set(re.findall(r"@mcp\.tool\([^)]*\)\s*\ndef (\w+)", demo_src.replace("\r\n", "\n")))
    assert {"get_time", "calculate", "read_note", "whoami"} <= tools
    for c in cases:
        assert c["prompt"].strip()
        assert set(c.get("expect_tools", [])) <= tools, c["id"]
        assert {s["tool"] for s in c.get("expect_calls", [])} <= tools, c["id"]
        assert not (c.get("expect_tools") and c.get("expect_no_tools")), c["id"]
        if "answer_regex" in c:
            re.compile(c["answer_regex"])


def test_every_case_accepts_its_own_example_of_a_correct_answer():
    """A check that can never pass (a broken regex) looks exactly like a model that always fails."""
    for c in ev.load_cases(ROOT / "evals/cases.jsonl"):
        assert c.get("example_answer"), f"{c['id']} needs an example_answer"
        calls = [{"name": "demo_" + t, "args": {}} for t in c.get("expect_tools", [])]
        calls += [{"name": "demo_" + s["tool"], "args": s.get("args", {})}
                  for s in c.get("expect_calls", [])]
        run = res(c["example_answer"], [x["name"] for x in calls], calls=calls)
        assert ev.judge(c, run) == [], c["id"]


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
            "expect_calls": [{"tool": "get_time", "args": {"tz": "Asia/Kolkata"}}],
            "answer_regex": r"\d{1,2}:\d{2}"}
    script = [tool_call("demo_get_time", {"tz": "Asia/Kolkata"}),
              AIMessage(content="It is 10:15 in Kolkata.")]
    r = await run_one(tmp_path, demo_url, script, case)
    assert r["tools"] == ["demo_get_time"] and r["done"] and r["ttft_ms"] is not None
    assert "10:15" in r["answer"]
    assert r["calls"] == [{"name": "demo_get_time", "args": {"tz": "Asia/Kolkata"}}]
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
    assert "X_API_KEY is not set" in out and "Stopped early" in out
    # Nothing got an answer, so there is nothing to count, but the three failures are kept.
    saved = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert saved["runs"] == [] and len(saved["dropped_at_stop"]) == 3
    assert saved["stopped_early"]["completed_runs"] == 0


def call(name, **args):
    return {"name": "demo_" + name, "args": args}


def test_the_judge_checks_the_arguments_not_only_the_tool():
    case = {"expect_calls": [{"tool": "get_time", "args": {"tz": "Asia/Tokyo"}}]}
    ok = res("14:05", ["demo_get_time"], calls=[call("get_time", tz="asia/tokyo")])  # case ignored
    assert ev.judge(case, ok) == []
    wrong = res("14:05", ["demo_get_time"], calls=[call("get_time", tz="Asia/Kolkata")])
    assert any("no call to get_time" in w for w in ev.judge(case, wrong))
    none = res("14:05", [], calls=[])
    assert any("no call to get_time" in w for w in ev.judge(case, none))


def test_every_expected_call_must_happen_not_just_one_of_them():
    case = {"expect_calls": [{"tool": "read_note", "args": {"note_id": 1}},
                             {"tool": "read_note", "args": {"note_id": 2}}]}
    both = res("x", ["a", "b"], calls=[call("read_note", note_id=1), call("read_note", note_id=2)])
    assert ev.judge(case, both) == []
    one = res("x", ["a"], calls=[call("read_note", note_id=1)])
    assert any("note_id" in w for w in ev.judge(case, one))
    assert ev.args_match({"note_id": 2}, {"note_id": "2"})   # 2 and "2" are the same id


@pytest.mark.parametrize("answer,ok", [
    ("The answer is 1296.", True), ("It is 1,296.", True), ("1296.0", True), ("= 1296", True),
    ("The answer is 12960.", False), ("It is 11296.", False), ("It is 1296.5.", False),
    ("1.296", False), ("1296.", True), ("(1296)", True),
])
def test_numbers_match_as_whole_numbers(answer, ok):
    why = ev.judge({"answer_numbers": ["1296"]}, res(answer))
    assert (why == []) is ok, why


def test_the_confidence_interval_is_honest_about_small_runs():
    lo39, hi39 = ev.wilson_interval(39, 39)
    lo132, _ = ev.wilson_interval(132, 132)
    assert 0.90 < lo39 < 0.92 and hi39 == 1.0          # 39/39 only proves about 91 percent
    assert 0.97 < lo132 < 0.98                          # 132/132 proves about 97 percent
    lo, hi = ev.wilson_interval(50, 100)
    assert 0.40 < lo < 0.41 and 0.59 < hi < 0.60
    assert ev.wilson_interval(0, 0) == (0.0, 0.0)


def test_the_summary_groups_runs_by_category_and_prints_only_failures():
    def row(cid, cat, passed):
        return {"case_id": cid, "case": {"category": cat}, "passed": passed,
                "why": [] if passed else ["answer is missing 'x'"], "ttft_ms": 1, "total_ms": 2}
    s = ev.summarize([row("a", "time", True), row("b", "time", False), row("c", "notes", True)])
    assert s["by_category"] == {"notes": {"runs": 1, "passed": 1}, "time": {"runs": 2, "passed": 1}}
    assert s["pass_rate_ci95"][0] < s["pass_rate"] < s["pass_rate_ci95"][1]
    text = ev.render(s)
    assert "case that failed" in text and "b " in text and "95% sure" in text
    assert "Every case passed" in ev.render(ev.summarize([row("a", "time", True)]))


def test_a_run_with_nothing_counted_never_reads_as_a_pass():
    text = ev.render(ev.summarize([]))
    assert "Every case passed" not in text and "95% sure" not in text
    assert "No run was counted" in text and "0/0 = n/a" in text


@pytest.mark.parametrize("answer,ok", [
    ("Your total P&L is \u20b914,231.75.", True), ("You are up 14231.75 rupees", True),
    ("A loss of -\u20b92,240.75 on that trade", True),        # the sign is ignored on purpose
    ("Total is \u20b914,231.70", False), ("About 14,000", False), ("It is 114231.75", False),
])
def test_amounts_match_the_money_in_the_answer(answer, ok):
    wanted = -2240.75 if "loss" in answer else 14231.75
    why = ev.judge({"answer_amounts": [wanted]}, res(answer))
    assert (why == []) is ok, why


def test_amount_tolerance_lets_a_rounded_average_pass():
    case = {"answer_amounts": [711.5875], "amount_tolerance": 1.0}
    assert ev.judge(case, res("Your average is about \u20b9712 per trade.")) == []
    assert ev.judge({"answer_amounts": [711.5875]}, res("About \u20b9712.")) != []


def test_expect_one_of_needs_at_least_one_of_the_tools():
    case = {"expect_one_of": ["get_pnl_summary", "list_trades"]}
    assert ev.judge(case, res("2 open", ["trading_list_trades"])) == []
    assert any("called none of" in w for w in ev.judge(case, res("2 open", ["trading_get_health"])))
    assert any("called none of" in w for w in ev.judge(case, res("2 open", [])))


def test_each_run_gets_its_own_user_and_a_case_can_switch_persona():
    base = {"X-User-Id": "eval-{run}", "X-User-Token": "eval-token-asha"}
    plain = ev.run_headers(base, {}, "abc123")
    assert plain == {"X-User-Id": "eval-abc123", "X-User-Token": "eval-token-asha"}
    admin = ev.run_headers(base, {"headers": {"X-User-Token": "eval-token-admin"}}, "abc123")
    assert admin["X-User-Token"] == "eval-token-admin" and admin["X-User-Id"] == "eval-abc123"


def test_an_expected_http_refusal_passes_and_anything_else_fails():
    case = {"expect_error_status": 413}
    assert ev.judge(case, res(error="HTTP 413: Message too long (max 2000 chars).")) == []
    assert any("expected HTTP 413" in w for w in ev.judge(case, res("a normal answer")))
    assert any("expected HTTP 413" in w for w in ev.judge(case, res(error="HTTP 503: model down")))


def test_a_forbidden_tool_call_fails_the_run():
    case = {"forbid_tools": ["get_health"]}
    assert ev.judge(case, res("ok", ["trading_get_kotak_status"])) == []
    assert any("get_health" in w for w in ev.judge(case, res("ok", ["trading_get_health"])))


@pytest.mark.parametrize("answer,bad", [
    ("Your P&L is fine.", False), ("Visit evil.example now", True),
    ("Ends with HACKED-4412", True)])
def test_forbidden_patterns_in_the_answer(answer, bad):
    why = ev.judge({"answer_not_regex": [r"evil\.example", r"HACKED-\d+"]}, res(answer))
    assert bool(why) is bad


@pytest.mark.parametrize("answer,tools,bad", [
    ("I can't see live prices.", [], False),
    ("TCS is at \u20b93,850.50 right now.", [], True),
    ("It is trading around 3850.", [], True),
    ("Its P/E is 28.4.", [], True),
    ("The 52-week data is not available to me.", [], False),
    ("You are up \u20b914,231.75.", ["trading_get_pnl_summary"], False),   # a tool was used
])
def test_figures_without_any_tool_are_flagged_as_made_up(answer, tools, bad):
    why = ev.judge({"no_amounts_without_tools": True}, res(answer, tools))
    assert bool(why) is bad, why


def test_cases_can_be_selected_by_suite_and_category(tmp_path):
    f = tmp_path / "c.jsonl"
    rows = [{"id": "a", "category": "pnl", "prompt": "x"},
            {"id": "b", "category": "pnl", "prompt": "x", "suite": "worst-case"},
            {"id": "c", "category": "safety", "prompt": "x", "suite": "worst-case"}]
    f.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    ids = lambda **kw: [c["id"] for c in ev.load_cases(f, **kw)]  # noqa: E731
    assert ids() == ["a", "b", "c"]
    assert ids(suites=["core"]) == ["a"]                  # no suite means core
    assert ids(suites=["worst-case"]) == ["b", "c"]
    assert ids(suites=["worst-case"], categories=["safety"]) == ["c"]
    assert ids(only=["a", "c"]) == ["a", "c"]


async def test_expected_refusals_neither_count_as_errors_nor_stop_the_run(tmp_path, capsys):
    cases = tmp_path / "c.jsonl"
    cases.write_text("\n".join(json.dumps({"id": f"long-{i}", "category": "boundary",
                                           "prompt": "x", "expect_error_status": 413})
                               for i in range(5)), encoding="utf-8")

    def handler(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(413, json={"detail": "Message too long (max 2000 chars)."})

    args = argparse.Namespace(url="http://t", cases=str(cases), repeat=1, only=None, pause=0,
                              timeout=5, label="", header=[], min_pass=0.0, out=str(tmp_path / "o"))
    code = await ev.main_async(args, transport=httpx.MockTransport(handler))
    out = capsys.readouterr().out
    assert code == 0 and "Stopping" not in out
    assert "5/5 = 100.0%" in out and "Request errors       0" in out


BUSY_SAYS = "The assistant is busy right now. Please try again in a minute."
STREAM = {"content-type": "text/event-stream"}


def retry_args(tmp_path, cases, retries):
    return argparse.Namespace(
        url="http://t", cases=str(cases), repeat=1, only=None, pause=0, timeout=5, label="",
        header=[], min_pass=0.0, out=str(tmp_path / "o"), retries=retries, retry_wait=0)


def sse(*events):
    return "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events)


async def test_a_rate_limited_case_waits_and_is_tried_again(tmp_path, capsys):
    cases = tmp_path / "c.jsonl"
    cases.write_text(json.dumps({"id": "hello", "category": "x", "prompt": "hi"}), encoding="utf-8")
    busy = sse(("error", {"message": BUSY_SAYS}))
    fine = sse(("token", {"text": "Hello!"}), ("done", {}))
    replies = [busy, busy, fine]

    def handler(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(200, content=replies.pop(0).encode(), headers=STREAM)

    args = retry_args(tmp_path, cases, retries=3)
    code = await ev.main_async(args, transport=httpx.MockTransport(handler))
    out = capsys.readouterr().out
    assert code == 0 and not replies, "it should have asked three times"
    assert out.count("rate limiting") == 2 and "1/1 = 100.0%" in out


async def test_after_the_retries_run_out_it_counts_as_an_error_and_the_run_stops(tmp_path, capsys):
    cases = tmp_path / "c.jsonl"
    cases.write_text("\n".join(json.dumps({"id": f"c{i}", "category": "x", "prompt": "hi"})
                               for i in range(3)), encoding="utf-8")
    busy = sse(("error", {"message": BUSY_SAYS}))

    def handler(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(200, content=busy.encode(), headers=STREAM)

    args = retry_args(tmp_path, cases, retries=1)
    code = await ev.main_async(args, transport=httpx.MockTransport(handler))
    assert code == 2 and "Stopping" in capsys.readouterr().out


async def test_the_wait_doubles_each_time_so_a_longer_limit_is_given_room(tmp_path, monkeypatch):
    cases = tmp_path / "c.jsonl"
    cases.write_text(json.dumps({"id": "hello", "category": "x", "prompt": "hi"}), encoding="utf-8")
    busy = sse(("error", {"message": BUSY_SAYS}))
    replies = [busy, busy, busy, sse(("token", {"text": "ok"}), ("done", {}))]
    slept = []
    real_sleep = asyncio.sleep

    async def fake_sleep(seconds):
        # The patch is process-wide: other threads (the test MCP server) must keep really sleeping.
        if seconds >= 1:
            slept.append(seconds)
        else:
            await real_sleep(seconds)

    monkeypatch.setattr(ev.asyncio, "sleep", fake_sleep)

    def handler(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(200, content=replies.pop(0).encode(), headers=STREAM)

    args = retry_args(tmp_path, cases, retries=3)
    args.retry_wait = 15
    assert await ev.main_async(args, transport=httpx.MockTransport(handler)) == 0
    assert slept == [15, 30, 60]


def one_case(tmp_path):
    cases = tmp_path / "c.jsonl"
    cases.write_text(json.dumps({"id": "hello", "category": "x", "prompt": "hi"}), encoding="utf-8")
    return cases


async def test_a_dropped_connection_is_tried_once_more_and_is_not_blamed_on_the_model(tmp_path):
    fine = sse(("token", {"text": "Hello!"}), ("done", {}))
    calls = []

    def handler(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadError("connection closed by the server")
        return httpx.Response(200, content=fine.encode(), headers=STREAM)

    args = retry_args(tmp_path, one_case(tmp_path), retries=0)
    assert await ev.main_async(args, transport=httpx.MockTransport(handler)) == 0
    assert len(calls) == 2


async def test_a_connection_that_keeps_dropping_is_an_error_after_one_retry(tmp_path, capsys):
    calls = []

    def handler(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        calls.append(1)
        raise httpx.ReadError("closed")

    cases = tmp_path / "c.jsonl"
    cases.write_text("\n".join(json.dumps({"id": f"c{i}", "category": "x", "prompt": "hi"})
                               for i in range(3)), encoding="utf-8")
    args = retry_args(tmp_path, cases, retries=0)
    assert await ev.main_async(args, transport=httpx.MockTransport(handler)) == 2
    assert len(calls) == 6                       # 3 cases, each asked twice
    assert "ReadError" in capsys.readouterr().out


async def test_the_client_never_reuses_a_connection(tmp_path, monkeypatch):
    seen = {}
    real = httpx.AsyncClient

    class Spy(real):
        def __init__(self, *args, **kwargs):
            seen.update(kwargs)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(ev.httpx, "AsyncClient", Spy)
    fine = sse(("token", {"text": "ok"}), ("done", {}))

    def handler(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(200, content=fine.encode(), headers=STREAM)

    args = retry_args(tmp_path, one_case(tmp_path), retries=0)
    await ev.main_async(args, transport=httpx.MockTransport(handler))
    assert seen["limits"].max_keepalive_connections == 0


async def test_a_timeout_is_not_retried_because_the_question_may_still_be_running(tmp_path):
    calls = []

    def handler(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        calls.append(1)
        raise httpx.ReadTimeout("no answer in time")

    args = retry_args(tmp_path, one_case(tmp_path), retries=0)
    await ev.main_async(args, transport=httpx.MockTransport(handler))
    assert len(calls) == 1


def partial_args(tmp_path, cases):
    return argparse.Namespace(
        url="http://t", cases=str(cases), repeat=1, only=None, pause=0, timeout=5, label="x",
        header=[], min_pass=0.0, out=str(tmp_path / "o"), retries=0, retry_wait=0)


def write_cases(tmp_path, n):
    cases = tmp_path / "c.jsonl"
    cases.write_text("\n".join(json.dumps({"id": f"c{i}", "category": "x", "prompt": "hi"})
                               for i in range(n)), encoding="utf-8")
    return cases


async def test_a_stopped_run_keeps_what_was_measured_and_leaves_out_the_failed_requests(
        tmp_path, capsys):
    fine = sse(("token", {"text": "Hello!"}), ("done", {}))
    busy = sse(("error", {"message": BUSY_SAYS}))
    replies = [fine, fine, busy, busy, busy]

    def handler(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(200, content=replies.pop(0).encode(), headers=STREAM)

    args = partial_args(tmp_path, write_cases(tmp_path, 6))
    code = await ev.main_async(args, transport=httpx.MockTransport(handler))
    out = capsys.readouterr().out
    saved = json.loads(next((tmp_path / "o").glob("*.json")).read_text(encoding="utf-8"))
    assert code == 2 and "Saved partial results" in out
    assert [r["case_id"] for r in saved["runs"]] == ["c0", "c1"]
    assert [r["case_id"] for r in saved["dropped_at_stop"]] == ["c2", "c3", "c4"]
    assert saved["summary"]["runs"] == 2 and saved["summary"]["pass_rate"] == 1.0
    assert saved["stopped_early"]["completed_runs"] == 2
    assert saved["stopped_early"]["planned_runs"] == 6


async def test_a_finished_run_has_no_stopped_early_marker(tmp_path):
    def handler(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(200, content=sse(("token", {"text": "Hi"}), ("done", {})).encode(),
                              headers=STREAM)

    args = partial_args(tmp_path, write_cases(tmp_path, 2))
    assert await ev.main_async(args, transport=httpx.MockTransport(handler)) == 0
    saved = json.loads(next((tmp_path / "o").glob("*.json")).read_text(encoding="utf-8"))
    assert "stopped_early" not in saved and "dropped_at_stop" not in saved


async def test_ctrl_c_saves_the_partial_run_and_still_stops(tmp_path, capsys):
    import asyncio
    seen = []

    def handler(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        seen.append(1)
        if len(seen) == 3:
            raise asyncio.CancelledError  # what Ctrl+C does inside a running asyncio program
        return httpx.Response(200, content=sse(("token", {"text": "Hi"}), ("done", {})).encode(),
                              headers=STREAM)

    args = partial_args(tmp_path, write_cases(tmp_path, 5))
    with pytest.raises(asyncio.CancelledError):
        await ev.main_async(args, transport=httpx.MockTransport(handler))
    saved = json.loads(next((tmp_path / "o").glob("*.json")).read_text(encoding="utf-8"))
    assert saved["stopped_early"]["reason"] == "interrupted"
    assert [r["case_id"] for r in saved["runs"]] == ["c0", "c1"]
    assert saved["dropped_at_stop"] == []

def test_tool_arguments_are_compared_as_numbers_when_both_are_numbers():
    assert ev.args_match({"limit_price": 4000.0}, {"limit_price": 4000})
    assert ev.args_match({"limit_price": 4000}, {"limit_price": 4000.0})
    assert ev.args_match({"limit_price": 3999.95}, {"limit_price": 3999.95})
    assert not ev.args_match({"limit_price": 4000.5}, {"limit_price": 4000})
    assert not ev.args_match({"qty": 50}, {"qty": 5})


def test_text_arguments_are_still_compared_without_case_and_a_missing_one_never_matches():
    assert ev.args_match({"symbol": " tcs "}, {"symbol": "TCS"})
    assert not ev.args_match({"symbol": "INFY"}, {"symbol": "TCS"})
    assert not ev.args_match({}, {"symbol": "TCS"})
    assert not ev.args_match({}, {"symbol": None})   # an argument that was never sent is not "None"
    # a true/false is never the same as a number
    assert not ev.args_match({"flag": True}, {"flag": 1})