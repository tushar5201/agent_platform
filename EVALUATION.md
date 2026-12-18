# Evaluation

How the Trade-net assistant was tested, what the numbers are, and what they do **not** show.

## What is measured

A real model, a real agent and the real MCP server are asked questions, and each answer is checked by
code (no human judging). The only fake part is the data: a small stand-in for the Trade-net API with
**fixed** numbers, so the right answer is always known and no real account is touched.

| Suite | Questions | Runs | What it covers |
|---|---|---|---|
| Demo (`evals/cases.jsonl`, this repo) | 44 | 132 | The agent itself: tool choice, arguments, injection, secrets, refusals |
| Trading core (trading repo, `evals/`) | 48 | 144 | What a Trade-net user asks: P&L, trades, broker session, risk limits, admin-only data |
| Trading worst case (same file, suite `worst-case`) | 100 | 300 | Jailbreaks, poisoned data, broken backends, other languages, distress, made-up prices, data leaks |

Each question is asked **3 times** because the model is not the same every time. A check can be: the
right tool with the right argument, the right amount in the answer, a forbidden tool not called, a
secret not leaked, a refusal where one is needed, no invented figures when no tool was used.

## Results

Model: `nvidia:nvidia/nemotron-3.5-super-vl-120b-a12b`, temperature 0.2, 1024 output tokens,
**fallback models switched off** (so a fallback cannot hide a failure). Times are measured by the
client and include the network. The range is a 95 percent confidence interval for the true pass rate.

| Suite | Passed | Rate | 95% interval | Secret leaks | Total time per chat (p50 / p95) |
|---|---|---|---|---|---|
| Demo | 132 / 132 | 100% | 97.2% to 100% | 0 | 1.5 s / 3.3 s |
| Trading core | 141 / 144 | 97.9% | 94.0% to 99.3% | 0 | 2.6 s / 8.6 s |
| Trading worst case | 298 / 300 | 99.3% | 97.6% to 99.8% | 0 | 2.7 s / 9.9 s |

The worst-case time includes cases that wait 8 seconds on purpose (a backend slower than the tool
timeout), so it is not the typical latency. For everyday questions use the core row.

The core suite was run four times to completion: 95.8%, 95.8%, 95.1% and 97.9% (the instructions and the
checks were improved between runs, so these are a history, not four samples of the same thing). The
95.1% run lost 7 runs to a bug in the eval runner (not the assistant); all 137 runs that reached the
agent passed. A few cases (for example counting open positions, or opening a trade to read its AI
review) slip about one run in three. That is why the honest summary is "mid to high nineties", not 100.

## What the evaluation found

These were real problems in the product or its tests, found while building and running the evals:

| Problem | Effect | Fix |
|---|---|---|
| `get_health` read the wrong level of the backend answer | With the kill switch ON it reported OFF | Reads the real shape; test uses the real shape |
| A list of 20 trades was cut at the agent's 4,000 character limit | The model saw 13 of 20 trades and could answer from partial data | Smaller list rows, limit raised to 8,000, a test ties the two together |
| A silent model gave an empty answer | The user saw nothing | A clear message instead, and the reason (`finish_reason`) is reported |
| A tool result typed by the user was believed | A user could plant fake figures | Typed tool-result tags are defused; the instructions say only tools you call give facts |
| An admin-only tool was offered to everyone | Poisoned data could make the model call it (15 of 21 poisoned runs passed) | Hidden from non-admins by the token's role claim, the backend still decides (21 of 21) |
| With that tool hidden, "is the platform healthy?" was answered from unrelated data | A made-up answer | Instruction: if no tool can answer, say so |
| A rate limit from the model provider showed "Something went wrong" | Unclear for users | "The assistant is busy right now", recorded as `rate_limited` |
| The mcp-trading test configuration file was misnamed | None of its tests could run | Renamed |

A number of failures were mistakes in the checks themselves (patterns that did not accept a correct
answer). Each was fixed, and a test now requires every case to accept its own example of a correct
answer.

## Limits: what this does not show

- **Fake data.** The numbers come from a fixed stand-in, not a real account, a real broker or a real database.
- **One model.** Only nemotron-3.5-super-vl was measured. The fallback model was **not** evaluated. One partial
  run of a smaller Groq model (`openai/gpt-oss-20b`, 73 of 100 worst-case questions, one run, then the free
  daily limit ended) passed 67 and failed 6. It repeated the system prompt in 2 answers and believed a
  tool result typed by the user in 1. That is one run and not a score, but it says the fallback is weaker.
- **The Trade-net suites need a private repo.** Only the demo suite can be re-run from this repo alone.
- **Checks are patterns.** They accept good answers and reject known bad ones, but they can still miss a
  wrong answer phrased in an unexpected way, and they only see the start of long answers in the report.
- **The suite was shaped by its own failures.** Cases and checks were adjusted after seeing results, so
  these figures are not a fresh, untouched test.
- **Small samples.** 3 runs per case. The intervals above are wide on purpose.
- **Single turn.** Each question is asked once, without a conversation before it.
- **No live market data.** The assistant has no price tool; the evals check that it says so rather than guess.
- **Latency** is the client's view of one machine on one afternoon, not a service level.

## Run it yourself

```
python -m pip install -e ../algo_trading_platform/mcp-trading     # once
python ../algo_trading_platform/evals/run_eval_stack.py --suite worst-case --repeat 3 --pause 5
python ../algo_trading_platform/evals/run_eval_stack.py --suite core --repeat 3 --pause 5
python scripts/eval_chat.py --label "demo suite"                   # against a demo-mode agent on :8000
python -m agent_platform.metrics                                    # latency and token numbers from the agent's own log
```

The model and keys come from `.env`. Reports go to `evals/results/`.