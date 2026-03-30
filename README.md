# 🧠 LLM Context & Routing Gateway

> **Enterprise middleware that sits between every application and every LLM provider.**
> It optimizes, compresses, secures, routes, and audits every request — automatically.

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-green.svg)](https://fastapi.tiangolo.com)
[![Tests](https://img.shields.io/badge/tests-90%20passing-brightgreen.svg)](#testing)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

---

## Table of Contents

1. [What Is This?](#1-what-is-this)
2. [How It Works — The Pipeline](#2-how-it-works--the-pipeline)
3. [Architecture](#3-architecture)
4. [Project Structure](#4-project-structure)
5. [Quick Start (Local, No Docker)](#5-quick-start-local-no-docker)
6. [Docker Deployment](#6-docker-deployment)
7. [API Reference](#7-api-reference)
8. [Configuration](#8-configuration)
9. [Supported Providers](#9-supported-providers)
10. [Context Optimization Deep Dive](#10-context-optimization-deep-dive)
11. [Security & Policy Engine](#11-security--policy-engine)
12. [Routing Logic](#12-routing-logic)
13. [Observability](#13-observability)
14. [Testing](#14-testing)
15. [Scaling & Production](#15-scaling--production)
16. [FAQ](#16-faq)

---

## 1. What Is This?

Most applications call LLM APIs directly — sending raw, unprocessed context and paying for every token. This gateway sits in the middle and handles everything:

```
Your App(s)
    │
    ▼
┌─────────────────────────────┐
│     LLM Gateway (this)      │
│  • Classify task & source   │
│  • Redact PII               │
│  • Deduplicate & compress   │
│  • Check answerability      │
│  • Route to best provider   │
│  • Cache responses          │
│  • Audit everything         │
└─────────────────────────────┘
    │           │           │
    ▼           ▼           ▼
Anthropic    OpenAI      Ollama (local)
```

**Why use a gateway instead of calling providers directly?**

| Problem | What this solves |
|---|---|
| Paying for repeated/duplicate tokens | Deduplication + caching |
| PII leaking to external APIs | Automatic redaction before any API call |
| Vendor lock-in | Provider-agnostic adapter layer |
| No visibility into costs | Per-request token + cost tracking |
| Sensitive data going to cloud LLMs | Forced local routing for high-sensitivity requests |
| Inconsistent context quality | Structured, source-aware optimization |
| No audit trail | Full PostgreSQL audit log for every request |

---

## 2. How It Works — The Pipeline

Every request through `/v1/complete` runs this exact sequence:

```
Request
  │
  ├─ 1. Validate & parse request
  ├─ 2. Check tenant permissions
  ├─ 3. Check Redis cache (return immediately if hit)
  ├─ 4. Apply PII redaction policy
  ├─ 5. Classify: task type + source type (auto-detect)
  ├─ 6. Compute token budget
  ├─ 7. Run source-specific processor:
  │       logs     → dedup repeated lines, count occurrences
  │       code     → slice by function/class, score relevance
  │       document → split by section, remove boilerplate
  │       json     → flatten, filter, aggregate arrays
  │       chat     → summarize old turns, keep recent exact
  ├─ 8. Rank chunks by relevance to query
  ├─ 9. Check answerability (are key entities in context?)
  ├─ 10. If insufficient → expand context (up to 3 rounds)
  ├─ 11. Split: stable prefix (cacheable) + dynamic suffix
  ├─ 12. Route to best provider based on:
  │       sensitivity, complexity, token count, cost preference
  ├─ 13. Call provider (with automatic fallback)
  ├─ 14. Write audit log to PostgreSQL
  ├─ 15. Cache response in Redis
  └─ 16. Return answer + metrics + evidence map + trace
```

---

## 3. Architecture

```
app/
├── api/               ← FastAPI routes + middleware
├── models/            ← Pydantic v2 request/response schemas
├── orchestration/     ← Main pipeline (pipeline.py)
├── context/           ← Optimization engine
│   ├── classifier.py  ← Task + source type detection
│   ├── budget.py      ← Token budget + stable/dynamic split
│   ├── answerability.py ← Entity coverage scoring
│   ├── engine.py      ← Orchestrates all context layers
│   └── processors/    ← Source-specific processors
│       ├── logs.py
│       ├── code.py
│       ├── document.py
│       ├── json_proc.py
│       └── chat.py
├── routing/           ← Provider + model selection
├── policy/            ← PII redaction, blocked content, tenant isolation
├── providers/         ← Adapter layer
│   ├── base.py        ← Abstract LLMProvider interface
│   ├── anthropic_adapter.py
│   ├── openai_adapter.py
│   ├── gemini_adapter.py  ← httpx-based
│   └── ollama_adapter.py  ← local models
├── observability/     ← Structlog, metrics store, OpenTelemetry
├── db/                ← SQLAlchemy async models + session
└── config.py          ← Pydantic Settings (env-driven)
```

---

## 4. Project Structure

```
llm-gateway/
├── app/                    # Application source
├── tests/
│   ├── unit/               # 76 unit tests (no external deps)
│   ├── integration/        # 14 API integration tests
│   └── load/               # Locust load test scenarios
├── docker/
│   └── prometheus.yml      # Prometheus scrape config
├── alembic/                # DB migrations
├── Dockerfile              # Multi-stage production image
├── docker-compose.yml      # Full stack (gateway + redis + postgres)
├── Makefile                # All common tasks as make commands
├── pyproject.toml          # Dependencies + tool config
├── .env.example            # All config options documented
└── README.md               # This file
```

---

## 5. Quick Start (Local, No Docker)

**Requirements:** Python 3.11+, no external services needed to start.

```bash
# 1. Clone
git clone https://github.com/rohith0456/llm-gateway.git
cd llm-gateway

# 2. Create virtual environment
python -m venv .venv
source .venv/bin/activate          # Linux/Mac
.venv\Scripts\activate             # Windows

# 3. Install dependencies
pip install -e ".[dev]"

# 4. Configure
cp .env.example .env
# Edit .env — add at least one API key:
#   ANTHROPIC_API_KEY=sk-ant-...
#   OPENAI_API_KEY=sk-...

# 5. Run
uvicorn app.main:app --port 8001 --reload
```

**Browse:**
- Swagger UI → http://localhost:8001/docs
- Health check → http://localhost:8001/v1/health
- Metrics → http://localhost:8001/v1/metrics

> **Note:** Without Redis/Postgres running, the server starts in *degraded* mode — caching and audit logging are disabled, but all API endpoints work normally.

---

## 6. Docker Deployment

**Full stack (recommended):**

```bash
cp .env.example .env
# Add your API keys to .env

make docker-up
# Gateway:  http://localhost:8000
# Docs:     http://localhost:8000/docs
```

**With observability (Prometheus + Jaeger):**

```bash
make docker-up-obs
# Prometheus: http://localhost:9090
# Jaeger UI:  http://localhost:16686
```

**With local models (Ollama):**

```bash
make docker-up-local
# Ollama:     http://localhost:11434
# Auto-routes high-sensitivity requests to local Llama3
```

**Stop everything:**

```bash
make docker-down
```

---

## 7. API Reference

### `POST /v1/complete` — Full optimized completion

Runs the entire pipeline: optimize → route → call LLM → return answer.

**Request:**
```json
{
  "task": "debug",
  "source_type": "logs",
  "query": "why does login fail on mobile",
  "context": "... your logs / code / document ...",
  "latency_mode": "balanced",
  "sensitivity": "medium",
  "tenant_id": "my-app",
  "preferred_provider": "anthropic"
}
```

| Field | Type | Default | Options |
|---|---|---|---|
| `task` | string | `"general"` | `qa`, `debug`, `summarize`, `compare`, `code`, `chat`, `extract`, `general` |
| `source_type` | string | `"mixed"` | `logs`, `code`, `document`, `json`, `chat`, `mixed` |
| `query` | string | required | Your question |
| `context` | string | `""` | Raw context to optimize |
| `latency_mode` | string | `"balanced"` | `fast`, `balanced`, `thorough` |
| `sensitivity` | string | `"medium"` | `low`, `medium`, `high`, `critical` |
| `tenant_id` | string | `"default"` | Any string for tenant isolation |
| `preferred_provider` | string | `null` | `anthropic`, `openai`, `gemini`, `ollama` |
| `token_budget` | int | `null` | 256–100000 |

**Response:**
```json
{
  "answer": "Login fails because the session token is expired...",
  "confidence": 0.85,
  "fallback_used": false,
  "provider_used": "anthropic",
  "model_used": "claude-3-5-haiku-20241022",
  "token_metrics": {
    "raw_tokens": 420,
    "optimized_tokens": 180,
    "compression_ratio": 0.571,
    "prompt_tokens": 215,
    "completion_tokens": 87,
    "estimated_cost_usd": 0.000162
  },
  "evidence_map": [
    { "chunk_id": "log_abc123", "source": "logs", "relevance_score": 0.95, "excerpt": "ERROR TokenExpired..." }
  ],
  "stage_latency": {
    "classify_ms": 1.2,
    "process_ms": 3.4,
    "optimize_ms": 0.8,
    "answerability_ms": 0.5,
    "routing_ms": 0.3,
    "provider_ms": 842.0,
    "total_ms": 848.2
  },
  "warnings": [],
  "trace_id": "a3f7b2c1d4e5f6a7",
  "request_id": "9b8c7d6e5f4a3b2c"
}
```

---

### `POST /v1/optimize` — Optimize context only (no LLM call)

Compresses and ranks your context without calling any LLM. Use this to preview what the gateway would send.

**Request:**
```json
{
  "source_type": "logs",
  "context": "... your raw context ...",
  "query": "optional — improves relevance ranking",
  "token_budget": 2048
}
```

**Response:**
```json
{
  "optimized_context": "... compressed context ...",
  "token_metrics": { "raw_tokens": 500, "optimized_tokens": 210, "compression_ratio": 0.58 },
  "evidence_map": [...],
  "warnings": []
}
```

---

### `POST /v1/evaluate` — Score context–answer quality

Evaluate whether a context is sufficient to answer a query, and whether an answer is faithful to the context.

**Request:**
```json
{
  "query": "why does the token expire",
  "context": "Session tokens expire after 24 hours...",
  "answer": "Tokens expire after 24 hours per session policy."
}
```

**Response:**
```json
{
  "relevance_score": 0.91,
  "faithfulness_score": 1.0,
  "completeness_score": 0.75,
  "overall_score": 0.88,
  "reasoning": "3/3 query entities found in context; evidence density=0.95",
  "warnings": []
}
```

---

### `GET /v1/health` — Health check

```json
{
  "status": "healthy",
  "version": "1.0.0",
  "environment": "development",
  "checks": {
    "redis": "ok",
    "database": "ok",
    "uptime_seconds": 142.3
  }
}
```

---

### `GET /v1/metrics` — Runtime metrics snapshot

```json
{
  "total_requests": 1240,
  "successful_requests": 1231,
  "failed_requests": 9,
  "cache_hits": 387,
  "fallback_count": 12,
  "avg_compression_ratio": 0.42,
  "avg_latency_ms": 743.2,
  "total_tokens_saved": 184200,
  "total_cost_usd": 1.847,
  "provider_breakdown": { "anthropic": 890, "openai": 341, "ollama": 9 }
}
```

---

## 8. Configuration

All settings are environment variables. Copy `.env.example` to `.env` and edit.

**Minimum required to get started:**

```env
ANTHROPIC_API_KEY=sk-ant-...     # or
OPENAI_API_KEY=sk-...            # at least one provider key
```

**Key settings:**

```env
# Which provider to use by default and for fallback
DEFAULT_PROVIDER=anthropic
FALLBACK_PROVIDER=openai

# Sensitivity threshold: "high" or "critical" forces local Ollama
# "low" or "medium" use cloud providers

# Cache
CACHE_TTL_SECONDS=300            # how long to cache responses

# Context budget
MAX_CONTEXT_TOKENS=100000        # hard ceiling per request

# Answerability
ANSWERABILITY_EXPAND_THRESHOLD=0.5   # below this → expand context
MAX_EXPANSION_ROUNDS=3

# Rate limiting
RATE_LIMIT_REQUESTS_PER_MINUTE=60

# Auth (disable in dev, always enable in production)
AUTH_ENABLED=false
JWT_SECRET_KEY=CHANGE_ME

# Observability
OTLP_ENABLED=false
OTLP_ENDPOINT=http://localhost:4317
```

See [`.env.example`](.env.example) for the full list with descriptions.

---

## 9. Supported Providers

| Provider | Status | Context Window | Streaming | Caching |
|---|---|---|---|---|
| **Anthropic** (Claude) | ✅ Full | 200K tokens | ✅ | ✅ |
| **OpenAI** (GPT-4o) | ✅ Full | 128K tokens | ✅ | ✅ |
| **Google Gemini** | ✅ httpx | 1M tokens | ✅ | ❌ |
| **Ollama** (local) | ✅ Full | 32K tokens | ✅ | ❌ |

**Adding a new provider** — implement the `LLMProvider` interface:

```python
from app.providers.base import LLMProvider, ProviderRequest, ProviderResponse

class MyProvider(LLMProvider):
    @property
    def provider_name(self) -> str: return "myprovider"
    def count_tokens(self, text: str) -> int: ...
    async def send_request(self, request: ProviderRequest) -> ProviderResponse: ...
    def supports_caching(self) -> bool: return False
    def supports_streaming(self) -> bool: return True
    def max_context_tokens(self) -> int: return 32_000
```

Then register it in `app/providers/__init__.py`.

---

## 10. Context Optimization Deep Dive

### How each processor works

**Logs** (`source_type: "logs"`)
- Groups identical/near-identical lines by MD5 fingerprint
- Replaces variable parts (timestamps, IDs, hex values) before hashing
- Collapses `N` occurrences into one representative + `[N occurrences]`
- Scores lines by log level: `CRITICAL > ERROR > WARN > INFO > DEBUG`
- Health-check noise automatically deprioritized

**Code** (`source_type: "code"`)
- Extracts individual function and class definitions as separate chunks
- Scores each block by query term overlap
- Strips pure comment lines
- Normalizes excess blank lines

**Documents** (`source_type: "document"`)
- Splits by markdown headers or ALL-CAPS section names
- Removes page numbers, copyright footers, confidentiality boilerplate
- Scores sections by query relevance
- Truncates very long sections at 3000 chars

**JSON** (`source_type: "json"`)
- Flattens nested structures to dot-notation keys
- Aggregates large arrays: shows `count`, `first`, and `last` element
- Groups by top-level key
- Gracefully handles malformed/mixed JSON

**Chat** (`source_type: "chat"`)
- Parses `user:`, `human:`, `assistant:`, `ai:` turn format
- Keeps last 6 turns verbatim (configurable)
- Summarizes older turns into a compact `<conversation_summary>` block

### Answerability scoring

Before sending to an LLM, the gateway scores whether the context can actually answer the query:

```
score = (entity_coverage × 0.5) + (evidence_density × 0.3) + (length_ratio × 0.2)
```

- **Entity coverage**: fraction of CamelCase terms, quoted phrases, error codes in the query that appear in context
- **Evidence density**: fraction of lines with substantial informative content
- **Length ratio**: normalized context length vs. minimum needed

If `score < threshold` (default 0.65), the gateway expands context (up to 3 rounds) before calling the LLM, and adds a warning to the response.

---

## 11. Security & Policy Engine

### PII Redaction

Automatically applied when `sensitivity` is `medium`, `high`, or `critical`:

| Type | Pattern | Replacement |
|---|---|---|
| Email | `user@domain.com` | `[REDACTED_EMAIL_abc123]` |
| Phone | `555-867-5309` | `[REDACTED_PHONE_abc123]` |
| SSN | `123-45-6789` | `[REDACTED_SSN_abc123]` |
| Credit card | `4111 1111 1111 1111` | `[REDACTED_CREDIT_CARD_abc123]` |
| API keys | `sk-abc123...` | `[REDACTED_API_KEY_abc123]` |
| Bearer tokens | `Bearer eyJ...` | `[REDACTED_BEARER_TOKEN_abc123]` |
| AWS keys | `AKIAIOSFODNN7EXAMPLE` | `[REDACTED_AWS_KEY_abc123]` |
| IPv4 | `192.168.1.1` | `[REDACTED_IPV4_abc123]` |

Placeholders are deterministic (MD5 of original value) so the same secret always gets the same placeholder — preserving referential integrity in the context.

### Sensitivity Routing

| `sensitivity` | Behavior |
|---|---|
| `low` | No redaction. Cloud providers allowed. |
| `medium` | PII redacted. Cloud providers allowed. |
| `high` | PII redacted. Forced to local Ollama. |
| `critical` | PII redacted. Forced to local Ollama. Stricter entity handling. |

### Blocked Content

The following patterns are blocked before any processing:
- `DROP TABLE`, `DELETE FROM`, `TRUNCATE TABLE` (SQL injection)
- `rm -rf`, `format c:`, `sudo rm` (destructive shell commands)

Blocked requests return `400 Bad Request` with a reason.

---

## 12. Routing Logic

The routing engine selects provider + model using this priority order:

```
1. Sensitivity lock
   └─ "high" or "critical" → Ollama (local, never leaves machine)

2. Preferred provider
   └─ User explicitly requested a provider → use it

3. Answerability + complexity upgrade
   └─ score < 0.5 OR task complexity ≥ 0.7 → premium model

4. Large context (>50K tokens)
   └─ → Anthropic (200K window)

5. Latency mode
   └─ "fast" → cheapest/fastest model
   └─ "thorough" → premium model
   └─ "balanced" → default model
```

**Task complexity scores:**

| Task | Score |
|---|---|
| `chat` | 0.2 |
| `qa` | 0.3 |
| `general` | 0.3 |
| `extract` | 0.4 |
| `summarize` | 0.4 |
| `compare` | 0.6 |
| `debug` | 0.7 |
| `code` | 0.8 |

---

## 13. Observability

### Structured logging

All logs are structured JSON in production, pretty-printed in development using `structlog`.

```
2026-03-30T11:40:59Z [info] gateway_starting version=1.0.0 environment=production
2026-03-30T11:40:59Z [info] request_completed method=POST path=/v1/complete status=200 duration_ms=843
2026-03-30T11:40:59Z [info] req=a3f7b2c1 provider=anthropic model=claude-3-5-haiku reason="Standard routing: task=debug latency=balanced"
```

### Metrics

`GET /v1/metrics` returns a live snapshot. Counters include:
- Total / successful / failed requests
- Cache hit rate
- Fallback usage count
- Average compression ratio
- Average latency
- Total tokens saved
- Total estimated cost
- Per-provider request breakdown

### OpenTelemetry (optional)

Set `OTLP_ENABLED=true` and `OTLP_ENDPOINT=http://jaeger:4317` to enable distributed tracing. Works with Jaeger, Tempo, Honeycomb, etc.

```bash
make docker-up-obs   # starts Jaeger at localhost:16686
```

---

## 14. Testing

```bash
# All tests
make test

# Unit tests only (fast, no external deps)
make test-unit

# Integration tests (spins up in-process FastAPI, mocks providers)
make test-integration

# With coverage report
make test-coverage

# Load test (requires running server)
make load-test
```

**Test breakdown:**

| Suite | Count | What it tests |
|---|---|---|
| `test_processors.py` | 20 | All 5 source processors with real inputs |
| `test_context_optimizer.py` | 19 | Classifier, engine, budget, stable/dynamic split |
| `test_answerability.py` | 9 | Scoring, thresholds, edge cases |
| `test_policy.py` | 11 | PII redaction patterns, blocked content, tenant validation |
| `test_routing.py` | 10 | All routing rules including sensitivity lock |
| `test_api_complete.py` | 14 | All 5 endpoints with mocked providers |
| **Total** | **90** | **all passing** |

---

## 15. Scaling & Production

### Single deployment for multiple apps

One gateway instance serves all your applications. Each app sends a `tenant_id` for isolation:

```json
{ "query": "...", "context": "...", "tenant_id": "my-mobile-app" }
```

### Scaling to 150+ concurrent users

| Component | Recommendation |
|---|---|
| **Gateway** | 2–4 uvicorn workers (`--workers 4`) or 2 containers behind nginx |
| **Redis** | Single instance handles >10K ops/s — more than enough |
| **PostgreSQL** | Handles audit writes async, non-blocking — never a bottleneck |
| **Provider API limits** | The real limit. Cache hit rate reduces pressure. |

```bash
# Production start command
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4 --log-level warning
```

### Infrastructure cost estimate (150 users)

| Component | Self-hosted | Managed |
|---|---|---|
| Gateway (2 vCPU, 1GB) | ~$5/month | ~$20/month |
| Redis | Free (same VM) | ~$0 (Redis Cloud free tier) |
| PostgreSQL | Free (same VM) | ~$0 (Supabase free tier) |
| **Total** | **~$5/month** | **~$20/month** |

The token savings from caching + compression typically pay for the infrastructure within the first few hundred requests.

---

## 16. FAQ

**Q: Does this work without Redis and PostgreSQL?**
A: Yes. The server starts in *degraded* mode. Caching and audit logging are disabled, but all API endpoints work. You can run a full demo with just `uvicorn`.

**Q: Can I add my own LLM provider?**
A: Yes. Implement the `LLMProvider` abstract class (5 methods) and register it in `app/providers/__init__.py`. See [Supported Providers](#9-supported-providers).

**Q: Is PII redaction reversible?**
A: No — by design. Placeholders are one-way. If you need to map back, store the original → placeholder mapping externally before sending to the gateway.

**Q: What happens if the primary provider fails?**
A: The pipeline catches the exception, logs a warning, and automatically retries with the fallback provider (configurable via `FALLBACK_PROVIDER`). `fallback_used: true` is set in the response.

**Q: Can I use this without any API keys (pure local)?**
A: Yes. Set `DEFAULT_PROVIDER=ollama` and run Ollama locally (`docker-compose --profile local-models up`). All requests route to local Llama3. Zero external API calls, zero cost.

**Q: How does caching work?**
A: Responses are cached in Redis keyed by `SHA256(tenant_id + query + context[:500] + task)`. TTL is configurable (default 5 minutes). Cache hits skip the entire pipeline and return in <5ms.

---

## License

MIT — see [LICENSE](LICENSE) for details.

---

*Built with FastAPI · Pydantic v2 · SQLAlchemy async · Redis · structlog · OpenTelemetry*
