# agent-platform

Reusable chat agent service: **LangChain v1 / LangGraph agent + MCP tools**, per-user auth passthrough, guardrails, SQLite memory, SSE streaming. Domain logic lives in pluggable **MCP tool packs**; this repo has no product-specific code.

```mermaid
flowchart LR
  B[Browser] -->|fetch stream| G[Your gateway: verifies user JWT]
  G -->|internal key + verified user id + user token| A[agent-platform API]
  A --> L[LangGraph agent + guardrails]
  L -->|MCP over HTTP, per-user headers| P1[Pack: demo]
  L -->|MCP over HTTP, per-user headers| P2[Pack: yours]
  L --- M[(SQLite: memory, audit, daily cap)]
```

## Quick start (standalone demo)
```bash
cp .env.example .env   # set GROQ_API_KEY
docker compose up --build   # http://localhost:8000
```
Local dev:
```bash
pip install -e ".[dev]" && pytest -q          # API tests
cd ui && pnpm install && pnpm test && pnpm build   # UI (React 19, Vite, Tailwind 4, zustand)
pnpm dev                                          # UI on :5173, proxies /v1 to the API on :8000
```
The UI is a reusable component: pass your own `api={{ getHeaders }}` to `<App />` to embed it behind real auth.

## Status (only what is built and tested)
| Feature | State |
|---|---|
| MCP tool loading from config file, per-request user headers | Built, tested against a live MCP server |
| React chat UI: streaming, markdown (raw HTML off), tool chips, stop, conversations sidebar, history reload | Built, tested, production build verified |
| SSE streaming (token, tool_start, tool_end, done) | Built, tested |
| SQLite memory, thread ids namespaced by verified user id | Built, tested |
| Guardrails: untrusted tool-result framing, secret redaction, injection flag, step limits, daily cap, kill switch, audit log | Built, tested |
| Provider fallback chain (primary model, then fallbacks on 429 or 5xx) | Built, tested with a fake failing model. **Not evaluated with a real fallback model** (a free-tier daily limit stopped the run) |
| Real NVIDIA model run and Docker compose run | Verified end to end |
| Evaluation: 222 questions on fixed fake data, judged by code | Built and measured, see [EVALUATION.md](EVALUATION.md) |
| Latency and token numbers (`python -m agent_platform.metrics`), cost only if prices are set | Built |
| `scripts/check_model.py` (tool-calling + latency check per provider) | Written |
| Human approval for risky actions, RAG, tracing | Planned, **not built** |

## Evaluation

222 questions (5 suites), each asked 3 times against a real model, checked by code. Latest runs: 97.9% on everyday questions (141 of 144), 98.7% on worst cases (296 of 300), and 90 of 90 on order drafting. The demo suite is from an earlier run. No secret leaked in any of these runs. Only the primary model was measured; the fallback model was not evaluated. The numbers, the real problems the evaluation found and what it does **not** show are in [EVALUATION.md](EVALUATION.md). The two Trade-net suites use a private repo, so only the demo suite can be re-run from this repo alone.

## Security model
- Only a gateway holding `AGENT_INTERNAL_KEY` can call `/v1/chat`. The user id comes from the gateway, never from the client.
- The user token is opaque, used only as an MCP header, never logged or stored.
- Tool output is data, not instructions: wrapped as `<tool_result trust="untrusted">`, redacted, truncated, injection-flagged.
- `AGENT_DEMO_MODE` bypasses the gateway for the demo UI. Never enable it in production.