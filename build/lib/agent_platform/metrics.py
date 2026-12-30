"""Run metrics from the agent's own SQLite file: latency percentiles, tool calls, tokens, cost.

Read-only, nothing leaves the machine, and no message text is ever stored.

    python -m agent_platform.metrics                  # last 7 days, dir from AGENT_DATA_DIR
    python -m agent_platform.metrics --days 1 --json
    python -m agent_platform.metrics --price-in-per-m 0.59 --price-out-per-m 0.79

Prices are USD per 1M tokens. Cost is only shown when you pass them: free tiers cost 0,
and a guessed price would be a made-up number.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import time
from pathlib import Path


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile (p in 0..100). None for an empty list."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def _pcts(values: list[float]) -> dict:
    return {f"p{p}": percentile(values, p) for p in (50, 95, 99)}


def summarize(db_path: str, days: float = 7, price_in_per_m: float | None = None,
              price_out_per_m: float | None = None) -> dict:
    since = time.time() - days * 86400
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        runs = con.execute(
            "SELECT model, outcome, ttft_ms, total_ms, model_calls, tool_calls, input_tokens, "
            "output_tokens FROM runs WHERE ts >= ?", (since,)).fetchall()
        tools = con.execute(
            "SELECT tool, ok, ms FROM audit WHERE ts >= ?", (since,)).fetchall()
    finally:
        con.close()

    n = len(runs)
    ok = [r for r in runs if r[1] == "ok"]
    outcomes = sorted({r[1] for r in runs})
    out: dict = {"days": days, "runs": n,
                 "outcomes": {o: sum(1 for r in runs if r[1] == o) for o in outcomes},
                 "ok_rate": round(len(ok) / n, 4) if n else None}
    out["total_ms"] = _pcts([r[3] for r in ok])
    out["ttft_ms"] = _pcts([r[2] for r in ok if r[2] is not None])
    if ok:
        out["avg_model_calls"] = round(sum(r[4] for r in ok) / len(ok), 2)
        out["avg_tool_calls"] = round(sum(r[5] for r in ok) / len(ok), 2)
    tin, tout = sum(r[6] for r in runs), sum(r[7] for r in runs)
    out["tokens"] = {"input": tin, "output": tout,
                     "avg_input_per_run": round(tin / n) if n else None,
                     "avg_output_per_run": round(tout / n) if n else None}
    if price_in_per_m is not None and price_out_per_m is not None and n:
        total = tin / 1e6 * price_in_per_m + tout / 1e6 * price_out_per_m
        out["cost_usd"] = {"total": round(total, 6), "per_run": round(total / n, 6)}
    out["models"] = {m: sum(1 for r in runs if r[0] == m) for m in sorted({r[0] for r in runs})}
    per_tool: dict[str, list] = {}
    for tool, ok_flag, ms in tools:
        per_tool.setdefault(tool, []).append((ok_flag, ms))
    out["tools"] = {
        t: {"calls": len(v), "fail_rate": round(sum(1 for o, _ in v if not o) / len(v), 4),
            **{k: x for k, x in _pcts([ms for _, ms in v]).items() if k != "p99"}}
        for t, v in sorted(per_tool.items())}
    return out


def _fmt(v) -> str:
    return "n/a" if v is None else f"{v:,.0f}"


def render(s: dict) -> str:
    rate = "n/a" if s["ok_rate"] is None else format(s["ok_rate"], ".1%")
    head = f"Last {s['days']:g} day(s): {s['runs']} runs, outcomes {s['outcomes']}, ok rate {rate}"
    if not s["runs"]:
        return head + "\nNo runs yet. Ask the agent a question first."

    def row(label: str, d: dict) -> str:
        return f"{label}  p50 {_fmt(d['p50'])}  p95 {_fmt(d['p95'])}  p99 {_fmt(d['p99'])}"

    lines = [head,
             row("Time to first token (ms)", s["ttft_ms"]),
             row("Total time per chat (ms)", s["total_ms"])]
    if "avg_tool_calls" in s:
        lines.append(f"Per chat: {s['avg_model_calls']} model calls and "
                     f"{s['avg_tool_calls']} tool calls (average)")
    k = s["tokens"]
    lines.append(f"Tokens: {k['input']:,} in, {k['output']:,} out "
                 f"({k['avg_input_per_run']:,} in and {k['avg_output_per_run']:,} out per chat)")
    if "cost_usd" in s:
        c = s["cost_usd"]
        lines.append(f"Cost: ${c['total']:.4f} total, ${c['per_run']:.5f} per chat")
    else:
        lines.append("Cost: not shown (pass --price-in-per-m and --price-out-per-m)")
    lines.append("Models: " + ", ".join(f"{m} x{n}" for m, n in s["models"].items()))
    for name, v in s["tools"].items():
        lines.append(f"  tool {name}: {v['calls']} calls, {v['fail_rate']:.0%} failed, "
                     f"p50 {_fmt(v['p50'])} ms, p95 {_fmt(v['p95'])} ms")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--data-dir", default=os.getenv("AGENT_DATA_DIR", "data"))
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--price-in-per-m", type=float)
    ap.add_argument("--price-out-per-m", type=float)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    db = Path(a.data_dir) / "agent.db"
    if not db.is_file():
        print(f"No agent.db in {a.data_dir}. Pass --data-dir.")
        return 2
    s = summarize(str(db), a.days, a.price_in_per_m, a.price_out_per_m)
    print(json.dumps(s, indent=2) if a.json else render(s))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
