# DisputeGuard 🛡️

An asynchronous, stateful AI agent service for dispute resolution built with **Python**, **FastAPI**, **Pydantic v2**, **LiteLLM**, and **ChromaDB**. Using a bounded tool-calling loop (`AgentState`), it investigates operational order records and vector-indexed platform policies before triaging delivery disputes into `REFUND`, `VOUCHER`, `REQUEST_INFO`, or `ESCALATE`.

[![Python](https://img.shields.io/badge/Python-3.11%2B-blue?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/Framework-FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Pydantic v2](https://img.shields.io/badge/Validation-Pydantic%20v2-e92063?logo=pydantic&logoColor=white)](https://docs.pydantic.dev/)
[![LiteLLM](https://img.shields.io/badge/LLM%20gateway-LiteLLM-black)](https://docs.litellm.ai/)
[![ChromaDB](https://img.shields.io/badge/Vector%20Store-ChromaDB-orange)](https://www.trychroma.com/)
[![Groq](https://img.shields.io/badge/Inference-Groq-f55036)](https://groq.com/)
[![Docker](https://img.shields.io/badge/Docker-ready-2496ED?logo=docker&logoColor=white)](Dockerfile)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Contents:** [Core features](#core-features) · [Architecture](#architecture) · [Decision taxonomy](#decision-taxonomy) · [Quickstart](#quickstart) · [API reference](#api-reference) · [Evaluation](#evaluation) · [Integration with inferrust-proxy](#integration-with-inferrust-proxy) · [Limitations](#limitations)

---

## Core features

- **Stateful tool-calling agent loop.** Instead of a single-shot prompt, `run_dispute_agent` maintains an explicit `AgentState` (`messages`, `tool_traces`, `step_count`, `max_steps=5`) and autonomously invokes tools before issuing a final verdict.
- **Order telemetry & RAG policy retrieval.** Exposes `get_order_details` (delivery status, promised vs. actual delivery time, item prices, and historical customer dispute rate) and `search_policy` (semantic retrieval over a ChromaDB policy collection) via a typed `TOOL_REGISTRY`.
- **Typed output & audit trace (Pydantic v2).** Final verdicts are validated against `DisputeResolution` (`decision`, `refund_amount`, `voucher_amount`, `customer_response`, `internal_reasoning`, `confidence_score`) and wrapped in `DisputeResponseWithTrace` with step count and per-tool latency telemetry.
- **Provider setup through LiteLLM.** Configured via `LLM_MODEL` (default: `groq/openai/gpt-oss-20b`).
- **Offline agentic evaluation.** `make eval` (or `uv run python evaluate.py`) benchmarks 10 dispute scenarios, verifying decision accuracy, tool-audit compliance (`get_order_details` invoked), and reasoning quality.

---

## Architecture

```mermaid
flowchart TD
    Client["Client / inferrust-proxy"] -->|"POST /v1/disputes/resolve"| API["DisputeGuard FastAPI :8000"]

    subgraph agent ["DisputeGuard Agent Loop (AgentState, max_steps=5)"]
        Validator["Pydantic v2 input validator"]
        Loop["Async LiteLLM Tool-Calling Loop"]
        Registry["TOOL_REGISTRY Dispatcher"]
        SchemaGuard["DisputeResolution JSON Parser"]
    end

    subgraph tools ["Registered Tools"]
        OrderDB["get_order_details (Order & Fraud Metrics)"]
        Chroma["search_policy (ChromaDB Vector Store)"]
    end

    API --> Validator
    Validator --> Loop
    Loop <-->|"tool_calls / tool outputs"| Registry
    Registry --> OrderDB
    Registry --> Chroma
    Loop -->|"Groq / gpt-oss-20b"| RemoteEngine["Upstream Inference API"]
    RemoteEngine -->|"Final JSON"| SchemaGuard
    SchemaGuard -->|"DisputeResponseWithTrace"| API
    API -->|"JSON verdict + traces"| Client
```

---

## Decision taxonomy

| Verdict | Trigger criteria |
| :--- | :--- |
| `REFUND` | Severe delivery delay (> 45 min over promised SLA) or unilateral cancellation by the restaurant (`refund_amount` set to `total_amount`). |
| `VOUCHER` | Single missing secondary item (e.g., drink) or minor packaging/sauce spill without ruining the main meal (`voucher_amount` set to item price or `10.0`). |
| `REQUEST_INFO` | Negligible delay (< 5 min within operational tolerance) or vague complaint lacking actionable details on a delivered order. |
| `ESCALATE` | Missing entire order without proof, high customer dispute rate (> `0.30`), GPS/delivery mismatch, tampered seal/wrong dish, or repeat aggressive claims requiring human audit. |

---

## Quickstart

### 1. Environment

Create a `.env` file in the project root:

```bash
GROQ_API_KEY="your-groq-api-key"
LLM_MODEL="groq/openai/gpt-oss-20b"
LOG_LEVEL="INFO"
PORT=8000
```

### 2. Docker

```bash
docker build -t disputeguard-api .
docker run -d --name disputeguard -p 8000:8000 --env-file .env disputeguard-api
```

### 3. Native Python (`uv`)

```bash
uv venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
uv sync

uv run uvicorn src.main:app --host 0.0.0.0 --port 8000 --reload
```

Interactive docs are served at `http://localhost:8000/docs`.

---

## API reference

### Resolve a dispute

`POST /v1/disputes/resolve`

Request:

```json
{
  "order_id": "ORD-101",
  "customer_id": "CUST-001",
  "dispute_text": "Já se passaram mais de 1 hora e meia do prazo estimado e não recebi minha refeição."
}
```

Example response (`200 OK`):

```json
{
  "resolution": {
    "decision": "REFUND",
    "refund_amount": 56.0,
    "voucher_amount": 0.0,
    "customer_response": "Sentimos muito pelo atraso na entrega do seu pedido ORD-101. Como o prazo excedeu nossa tolerância operacional, realizamos o estorno integral de R$ 56,00.",
    "internal_reasoning": "Pedido ORD-101 apresenta atraso calculado de 90 minutos (125 min vs. 35 min prometidos), superando o limite de 45 minutos da POL-01 para reembolso integral.",
    "confidence_score": 0.98
  },
  "steps_taken": 3,
  "tools_called": [
    "get_order_details",
    "search_policy"
  ],
  "traces": [
    {
      "step": 1,
      "tool_name": "get_order_details",
      "arguments": {
        "order_id": "ORD-101"
      },
      "output": "{\"order_id\": \"ORD-101\", \"calculated_delay_minutes\": 90, \"total_amount\": 56.0}",
      "latency_ms": 0.42
    },
    {
      "step": 2,
      "tool_name": "search_policy",
      "arguments": {
        "query": "atraso superior a 45 minutos pedido nao entregue"
      },
      "output": "{\"matched_policies\": [\"POL-01 (Atraso Severo e Cancelamento)...\"]}",
      "latency_ms": 18.15
    }
  ]
}
```

---

## Evaluation

### Method

`uv run python evaluate.py` runs 10 dispute scenarios (`TC-01` to `TC-10`) against `run_dispute_agent` using `groq/openai/gpt-oss-20b`. Each test case passes only if:

1. The final `decision` matches the expected verdict.
2. The agent audited the order by calling `get_order_details` (`Taxa de Auditoria`).
3. The `internal_reasoning` passes a two-tier audit (bilingual keyword check with an LLM-as-a-Judge fallback).

### Report

```text
===========================================================================
BENCHMARK AGÊNTICO: DISPUTEGUARD (groq/openai/gpt-oss-20b)
===========================================================================
[PASS] TC-01 | Steps: 3 | Tools: ['get_order_details', 'search_policy'] | 3214ms
       Decisão Esperada: REFUND | Obtida: REFUND
[PASS] TC-02 | Steps: 2 | Tools: ['get_order_details'] | 2455ms
       Decisão Esperada: ESCALATE | Obtida: ESCALATE
[PASS] TC-03 | Steps: 3 | Tools: ['get_order_details', 'search_policy'] | 1943ms
       Decisão Esperada: REQUEST_INFO | Obtida: REQUEST_INFO
[PASS] TC-04 | Steps: 3 | Tools: ['get_order_details', 'search_policy'] | 29075ms
       Decisão Esperada: VOUCHER | Obtida: VOUCHER
[PASS] TC-05 | Steps: 3 | Tools: ['get_order_details', 'search_policy'] | 2465ms
       Decisão Esperada: REFUND | Obtida: REFUND
[PASS] TC-06 | Steps: 3 | Tools: ['get_order_details', 'search_policy'] | 27124ms
       Decisão Esperada: VOUCHER | Obtida: VOUCHER
[PASS] TC-07 | Steps: 3 | Tools: ['get_order_details', 'search_policy'] | 27559ms
       Decisão Esperada: ESCALATE | Obtida: ESCALATE
[PASS] TC-08 | Steps: 3 | Tools: ['get_order_details', 'search_policy'] | 45467ms
       Decisão Esperada: ESCALATE | Obtida: ESCALATE
[PASS] TC-09 | Steps: 3 | Tools: ['get_order_details', 'search_policy'] | 14242ms
       Decisão Esperada: ESCALATE | Obtida: ESCALATE
[PASS] TC-10 | Steps: 3 | Tools: ['get_order_details', 'search_policy'] | 27551ms
       Decisão Esperada: REQUEST_INFO | Obtida: REQUEST_INFO

---------------------------------------------------------------------------
RELATÓRIO CONSOLIDADO DE PERFORMANCE E GOVERNANÇA AGÊNTICA
---------------------------------------------------------------------------
Acurácia Global:      100.0% (10/10)
Taxa de Auditoria:    100.0% (chamou get_order_details)
Tempo Total do Batch: 181099.01 ms
Latência Média:       18109.75 ms
Latência P95:         45467.39 ms
===========================================================================
```

### How to read these results

- **Adaptive tool usage:** In 9 out of 10 cases, the agent executed 3 steps (`get_order_details` $\rightarrow$ `search_policy` $\rightarrow$ final JSON). In `TC-02`, once `get_order_details` returned a `0.60` historical dispute rate, the agent short-circuited directly to `ESCALATE` in 2 steps without an extra vector query.
- **Unthrottled vs. throttled latency:** Multi-turn tool calling multiplies per-case token consumption. Unthrottled 2-to-3-step runs (`TC-01`, `TC-02`, `TC-03`, `TC-05`) completed in **1.94 s – 3.21 s**, whereas later cases (`TC-04`, `TC-06`–`TC-10`) include incremental HTTP 429 backoff sleeps (`4 s`, `8 s`, `12 s`, `16 s`) against Groq's free-tier TPM limit.
- **Direct execution:** This benchmark invokes the provider directly and does not route through `inferrust-proxy`.

---

## Integration with inferrust-proxy

[inferrust-proxy](https://github.com/kaioken13/inferrust-proxy) sits in front of DisputeGuard on port `3000` to provide Redis-backed idempotency caching and rate limiting at the edge. Clone both repositories side by side, export `GROQ_API_KEY`, and bring up the combined stack via `docker-compose.integration.yml` (documented in the proxy repository):

```bash
# Start DisputeGuard + Redis + inferrust-proxy together (from the inferrust-proxy directory)
export GROQ_API_KEY="your-groq-api-key"
docker compose -f docker-compose.integration.yml up --build -d

# Send a dispute through the Rust gateway: Cache MISS on the first call, HIT on retries with the same key
curl -i -X POST http://localhost:3000/v1/disputes/resolve \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: dispute-retry-uuid-991" \
  -d '{
    "order_id": "ORD-101",
    "customer_id": "CUST-001",
    "dispute_text": "Já se passaram mais de 1 hora e meia do prazo estimado e não recebi minha refeição."
  }'
```

- **Cache MISS:** the request traverses the Rust proxy to DisputeGuard, runs the multi-step agent loop, and caches the resulting `DisputeResponseWithTrace` in Redis for 24 hours.
- **Cache HIT:** the proxy serves the stored decision directly from Redis in under 5 ms without triggering another multi-turn LLM loop.
- **What the proxy helps with:** client retries sharing the same `Idempotency-Key` receive the cached resolution instead of firing duplicate LLM tool-calling loops or double-issuing refunds.
- **What it does not help with:** distinct disputes arriving in a burst still reach the upstream inference provider and remain subject to its token/request rate limits, and idempotency keys match on the header rather than hashing the request payload.

---

## Limitations

- **Prompt injection.** Customer text is untrusted input to a model that influences refunds. Strict Pydantic schema validation, grounded tool outputs, and the `ESCALATE` path are the primary defenses.
- **In-memory mock order store & ephemeral ChromaDB.** `MOCK_ORDERS` and the default ChromaDB client run in memory for local reproducibility; production deployments require persistent operational databases and a managed/persistent vector store.
- **No outright rejection.** Unsubstantiated or out-of-policy claims route to `REQUEST_INFO` or `ESCALATE` rather than an automated `REJECT`.
- **No human review loop.** The output is an audited policy recommendation; final ledger settlement and chargeback authorization remain with downstream payment services.
- **Small evaluation.** Ten author-written scenarios, one run, one model.

---

## 👨‍💻 Author

**Thiago Aragão da Silva**<br/>
Data Science undergraduate at University of São Paulo (ICMC-USP)<br/>
Focus: Systems Engineering, MLOps & High-Performance AI Gateways<br/>
[GitHub](https://github.com/kaioken13) · [LinkedIn](https://www.linkedin.com/in/thiagoaragao147/)

## 📜 License

MIT License. See [LICENSE](LICENSE) for details.
