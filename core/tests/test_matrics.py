import sqlite3

from conftest import gw_headers, tool_call
from langchain_core.messages import AIMessage

from agent_platform import metrics


def chat(c, msg="hi", conv="c1"):
    return c.post("/v1/chat", json={"message": msg, "conversation_id": conv}, headers=gw_headers())


def summary(c, **kw):
    return metrics.summarize(c.app.state.store.path, **kw)


def test_percentile_is_nearest_rank():
    data = list(range(1, 101))
    assert metrics.percentile(data, 50) == 50
    assert metrics.percentile(data, 95) == 95
    assert metrics.percentile(data, 99) == 99
    assert metrics.percentile([7], 99) == 7
    assert metrics.percentile([], 50) is None
    assert metrics.percentile([30, 10, 20], 50) == 20  # unsorted input


def test_a_plain_answer_is_recorded_with_timing_and_tokens(make_client):
    c, _ = make_client([AIMessage(content="hello", usage_metadata={
        "input_tokens": 120, "output_tokens": 30, "total_tokens": 150})])
    assert chat(c).status_code == 200
    s = summary(c)
    assert s["runs"] == 1 and s["outcomes"] == {"ok": 1} and s["ok_rate"] == 1.0
    assert s["tokens"]["input"] == 120 and s["tokens"]["output"] == 30
    assert s["ttft_ms"]["p50"] is not None and s["total_ms"]["p50"] >= s["ttft_ms"]["p50"]
    assert s["avg_model_calls"] == 1 and s["avg_tool_calls"] == 0


def test_tool_runs_count_calls_and_tokens_across_model_calls(make_client):
    usage = {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110}
    first = tool_call("demo_get_time", {"tz": "UTC"})
    first.usage_metadata = usage
    c, _ = make_client([first, AIMessage(content="It is noon.", usage_metadata=usage)])
    chat(c)
    s = summary(c)
    assert s["avg_model_calls"] == 2 and s["avg_tool_calls"] == 1
    assert s["tokens"]["input"] == 200 and s["tokens"]["output"] == 20
    assert s["tools"]["demo_get_time"]["calls"] == 1


def test_a_failed_run_is_recorded_as_error_and_excluded_from_latency(make_client):
    c, _ = make_client([])  # the fake model has nothing to say and raises
    chat(c)
    s = summary(c)
    assert s["outcomes"] == {"error": 1} and s["ok_rate"] == 0.0
    assert s["total_ms"]["p50"] is None


def test_cost_only_appears_when_prices_are_given(make_client):
    c, _ = make_client([AIMessage(content="x", usage_metadata={
        "input_tokens": 1_000_000, "output_tokens": 500_000, "total_tokens": 1_500_000})])
    chat(c)
    assert "cost_usd" not in summary(c)
    cost = summary(c, price_in_per_m=1.0, price_out_per_m=2.0)["cost_usd"]
    assert cost == {"total": 2.0, "per_run": 2.0}


def test_runs_store_no_message_text(make_client):
    c, _ = make_client([AIMessage(content="the answer is blue")])
    chat(c, "my secret question about purple")
    con = sqlite3.connect(c.app.state.store.path)
    dump = " ".join(str(v) for row in con.execute("SELECT * FROM runs") for v in row)
    assert "purple" not in dump and "blue" not in dump


def test_a_broken_metrics_write_never_breaks_the_chat(make_client, monkeypatch):
    c, _ = make_client([AIMessage(content="still works")])

    async def boom(**kw):
        raise RuntimeError("disk full")

    monkeypatch.setattr(c.app.state.store, "record_run", boom)
    r = chat(c)
    assert r.status_code == 200 and "event: done" in r.text and "event: error" not in r.text


def test_cli_prints_a_readable_report(make_client, capsys):
    c, _ = make_client([AIMessage(content="hi")])
    chat(c)
    data_dir = str(c.app.state.store.path).rsplit("agent.db", 1)[0]
    assert metrics.main(["--data-dir", data_dir]) == 0
    out = capsys.readouterr().out
    assert "Time to first token" in out and "p95" in out and "Cost: not shown" in out
    assert metrics.main(["--data-dir", "/nonexistent-dir"]) == 2


def test_empty_database_reports_no_runs(tmp_path):
    import asyncio

    from agent_platform.store import Store
    store = Store(str(tmp_path / "agent.db"))
    asyncio.run(store.open())
    asyncio.run(store.close())
    s = metrics.summarize(str(tmp_path / "agent.db"))
    assert s["runs"] == 0 and s["ok_rate"] is None
    assert "No runs yet" in metrics.render(s)
