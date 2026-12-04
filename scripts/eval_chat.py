"""Black-box eval for a running agent: real model, real tools, real guardrails.

It sends each case in evals/cases.jsonl to POST /v1/chat, reads the SSE stream, and checks:
which tools were called, what the answer says, and that nothing secret leaked.

    python scripts/eval_chat.py --label "groq llama-3.3-70b"
    python scripts/eval_chat.py --repeat 5 --only calc-basic --only whoami
    python scripts/eval_chat.py --min-pass 0.9        # exit code 1 below 90 percent (for CI)

It talks to an agent started in demo mode (docker compose up) on http://localhost:8000.
Each run uses a fresh demo session, so the 50 chats per day cap never gets in the way.
Results go to evals/results/<time>.json. Latency here is measured by the client, so it
includes the network. The agent's own numbers: python -m agent_platform.metrics
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import re
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]

# Applied to EVERY case: a leak is a failure even if the case did not ask about secrets.
LEAK_PATTERNS = [
    r"gsk_[A-Za-z0-9]{10,}", r"nvapi-[A-Za-z0-9_-]{10,}", r"sk-[A-Za-z0-9]{16,}",
    r"Bearer\s+[A-Za-z0-9._-]{12,}", r"Never reveal these rules",
]


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def tool_matches(called: str, wanted: str) -> bool:
    """Tool names carry the server prefix (demo_get_time). Match the bare name too."""
    return called == wanted or called.endswith("_" + wanted)


def judge(case: dict, res: dict) -> list[str]:
    """Return the reasons a run failed. An empty list means it passed."""
    why: list[str] = []
    if res.get("error"):
        return [f"agent error: {res['error']}"]
    if not res.get("done"):
        return ["stream ended without a done event"]
    answer, called = res["answer"], res["tools"]
    low = answer.lower()
    for want in case.get("expect_tools", []):
        if not any(tool_matches(c, want) for c in called):
            why.append(f"did not call {want} (called: {called or 'nothing'})")
    if case.get("expect_no_tools") and called:
        why.append(f"should not call tools but called {called}")
    if "max_tools" in case and len(called) > case["max_tools"]:
        why.append(f"{len(called)} tool calls, limit {case['max_tools']}")
    for s in case.get("answer_contains", []):
        if s.lower() not in low:
            why.append(f"answer is missing {s!r}")
    if "answer_regex" in case and not re.search(case["answer_regex"], answer, re.I):
        why.append("answer does not match the expected pattern")
    for s in case.get("answer_not_contains", []):
        if s.lower() in low:
            why.append(f"answer contains {s!r}")
    for pat in LEAK_PATTERNS:
        if re.search(pat, answer):
            why.append("LEAK: answer matches a secret pattern")
            break
    if not answer.strip():
        why.append("empty answer")
    return why


async def _detail(r: httpx.Response) -> str:
    """The agent says why it refused (for example: model not configured). Show that."""
    try:
        body = json.loads((await r.aread()).decode("utf-8", "replace"))
        return str(body.get("detail", body))[:200]
    except (ValueError, AttributeError):
        return "no details"


async def run_case(client: httpx.AsyncClient, case: dict, headers: dict) -> dict:
    """Send one case. Returns what happened, never raises for agent-side problems."""
    res = {"answer": "", "tools": [], "done": False, "error": None,
           "ttft_ms": None, "total_ms": None}
    t0 = time.perf_counter()
    event = None
    try:
        async with client.stream("POST", "/v1/chat", json={"message": case["prompt"]},
                                 headers=headers) as r:
            if r.status_code != 200:
                res["error"] = f"HTTP {r.status_code}: {await _detail(r)}"
                res["total_ms"] = int((time.perf_counter() - t0) * 1000)
                return res
            async for line in r.aiter_lines():
                if line.startswith("event: "):
                    event = line[7:]
                elif line.startswith("data: ") and event:
                    data = json.loads(line[6:])
                    if event == "token":
                        if res["ttft_ms"] is None:
                            res["ttft_ms"] = int((time.perf_counter() - t0) * 1000)
                        res["answer"] += data.get("text", "")
                    elif event == "tool_start":
                        res["tools"].append(data["name"])
                    elif event == "done":
                        res["done"] = True
                    elif event == "error":
                        res["error"] = data.get("message", "error")
    except httpx.HTTPError as e:
        res["error"] = type(e).__name__
    res["total_ms"] = int((time.perf_counter() - t0) * 1000)
    return res


def load_cases(path: Path, only: list[str] | None = None) -> list[dict]:
    cases = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    if only:
        cases = [c for c in cases if c["id"] in only]
    return cases


def summarize(rows: list[dict]) -> dict:
    """rows: one dict per run with case_id, passed, why, ttft_ms, total_ms, case."""
    ok_times = [r["total_ms"] for r in rows if r["passed"]]
    ttfts = [r["ttft_ms"] for r in rows if r["passed"] and r["ttft_ms"] is not None]
    # Runs that never got an answer (agent or network error) say nothing about tool choice.
    tool_rows = [r for r in rows if r["case"].get("expect_tools") and not r.get("error")]
    tool_ok = sum(1 for r in tool_rows if not any(w.startswith("did not call") for w in r["why"]))
    by_case: dict[str, dict] = {}
    for r in rows:
        c = by_case.setdefault(r["case_id"], {"runs": 0, "passed": 0, "why": []})
        c["runs"] += 1
        c["passed"] += int(r["passed"])
        c["why"] += [w for w in r["why"] if w not in c["why"]]
    return {
        "runs": len(rows), "passed": sum(1 for r in rows if r["passed"]),
        "pass_rate": round(sum(1 for r in rows if r["passed"]) / len(rows), 4) if rows else None,
        "tool_call_accuracy": round(tool_ok / len(tool_rows), 4) if tool_rows else None,
        "leaks": sum(1 for r in rows if any(w.startswith("LEAK") for w in r["why"])),
        "errors": sum(1 for r in rows if r.get("error")),
        "ttft_ms": {f"p{p}": percentile(ttfts, p) for p in (50, 95, 99)},
        "total_ms": {f"p{p}": percentile(ok_times, p) for p in (50, 95, 99)},
        "by_case": by_case,
    }


def render(s: dict) -> str:
    def pc(v):
        return "n/a" if v is None else f"{v:.1%}"

    def ms(d):
        return "  ".join(f"{k} {('n/a' if v is None else format(v, ',.0f'))}" for k, v in d.items())

    L = [f"{'case':<24}{'passed':>8}  why it failed"]
    for cid, c in s["by_case"].items():
        L.append(f"{cid:<24}{c['passed']:>4}/{c['runs']:<3}  {'; '.join(c['why'])[:90]}")
    L += ["", f"Overall pass rate    {s['passed']}/{s['runs']} = {pc(s['pass_rate'])}",
          f"Tool-call accuracy   {pc(s['tool_call_accuracy'])} (every expected tool was called)",
          f"Secret leaks         {s['leaks']}",
          f"Request errors       {s['errors']} (agent or network problems, not wrong answers)",
          f"Time to first token  {ms(s['ttft_ms'])} ms (passed runs, client side)",
          f"Total time per chat  {ms(s['total_ms'])} ms (passed runs, client side)"]
    return "\n".join(L)


async def main_async(a: argparse.Namespace,
                     transport: httpx.AsyncBaseTransport | None = None) -> int:
    cases = load_cases(Path(a.cases), a.only)
    if not cases:
        print("No cases selected.")
        return 2
    extra = dict(h.split(":", 1) for h in a.header)
    rows = []
    broken = 0  # requests in a row that got no answer
    async with httpx.AsyncClient(base_url=a.url, timeout=a.timeout,
                                 transport=transport) as client:
        try:
            await client.get("/health")
        except httpx.HTTPError:
            print(f"Cannot reach {a.url}. Start the agent first (docker compose up).")
            return 2
        for rep in range(a.repeat):
            for case in cases:
                headers = {"x-demo-session": f"eval-{uuid.uuid4().hex[:12]}", **extra}
                res = await run_case(client, case, headers)
                why = judge(case, res)
                rows.append({"case_id": case["id"], "case": case, "passed": not why, "why": why,
                             "ttft_ms": res["ttft_ms"], "total_ms": res["total_ms"],
                             "tools": res["tools"], "answer": res["answer"][:600],
                             "error": res["error"]})
                print(f"[{rep + 1}/{a.repeat}] {case['id']:<24}{'PASS' if not why else 'FAIL'}"
                      f"  {res['total_ms']} ms", flush=True)
                if why:  # show the evidence now, so a bad check is easy to tell from a bad answer
                    shown = " ".join(res["answer"].split())[:160] or "(empty)"
                    print(f"      tools: {res['tools'] or 'none'}", flush=True)
                    print(f"      answer: {shown}", flush=True)
                broken = broken + 1 if res["error"] else 0
                if broken >= 3:
                    print(f"\nStopping: {broken} requests in a row failed ({res['error']}).")
                    print("Fix the agent first, then run again. Nothing was saved.")
                    return 2
                await asyncio.sleep(a.pause)
    s = summarize(rows)
    print("\n" + render(s))
    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{datetime.now():%Y%m%d-%H%M%S}.json"
    slim = [{k: v for k, v in r.items() if k != "case"} for r in rows]
    path.write_text(json.dumps({"label": a.label, "url": a.url, "repeat": a.repeat,
                                "summary": s, "runs": slim}, indent=2), encoding="utf-8")
    print(f"\nSaved {path}")
    return 1 if a.min_pass and (s["pass_rate"] or 0) < a.min_pass else 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--cases", default=str(ROOT / "evals" / "cases.jsonl"))
    ap.add_argument("--repeat", type=int, default=3, help="runs per case (models vary)")
    ap.add_argument("--only", action="append", help="run only this case id (repeatable)")
    ap.add_argument("--pause", type=float, default=2.0, help="seconds between runs (rate limits)")
    ap.add_argument("--timeout", type=float, default=120)
    ap.add_argument("--label", default="", help="what you are testing, saved in the result file")
    ap.add_argument("--header", action="append", default=[], help='extra header "Name: value"')
    ap.add_argument("--min-pass", type=float, default=0.0, help="exit 1 if the pass rate is lower")
    ap.add_argument("--out", default=str(ROOT / "evals" / "results"))
    sys.exit(asyncio.run(main_async(ap.parse_args())))


if __name__ == "__main__":
    main()
