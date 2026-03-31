"""
LLM Gateway — Live Demo Script
================================
Run the gateway first:
    uvicorn app.main:app --port 8001 --reload

Then run this script:
    python demo.py

This script fires 5 real requests through the gateway and prints
side-by-side before/after token counts so the team can see savings live.
"""

import asyncio
import json
import os
import time

import httpx

GATEWAY = "http://localhost:8001/v1"

# ─── Demo payloads ────────────────────────────────────────────────────────────

DEMOS = [
    # ── 1. Log debugging (lots of duplicate lines → high compression) ──────────
    {
        "label": "🔴 DEMO 1 — Log Debugging (shows compression + dedup)",
        "endpoint": "/complete",
        "payload": {
            "task": "debug",
            "source_type": "logs",
            "query": "Why does login fail for mobile users?",
            "context": """
2024-01-15T10:00:01Z INFO  GET /health 200 2ms
2024-01-15T10:00:02Z INFO  GET /health 200 2ms
2024-01-15T10:00:03Z INFO  GET /health 200 2ms
2024-01-15T10:00:04Z INFO  GET /health 200 3ms
2024-01-15T10:00:05Z INFO  GET /health 200 2ms
2024-01-15T10:00:06Z INFO  GET /health 200 2ms
2024-01-15T10:00:07Z INFO  GET /health 200 2ms
2024-01-15T10:00:08Z INFO  GET /health 200 2ms
2024-01-15T10:01:12Z ERROR AuthService  Token validation failed: TokenExpiredException for user_id=mobile_u99 device=iPhone
2024-01-15T10:01:13Z WARN  SessionStore Stale session found for user_id=mobile_u99, created_at=2024-01-14T08:00:00Z
2024-01-15T10:01:14Z ERROR AuthService  Token validation failed: TokenExpiredException for user_id=mobile_u47 device=iPhone
2024-01-15T10:01:15Z ERROR AuthService  Token validation failed: TokenExpiredException for user_id=mobile_u83 device=Android
2024-01-15T10:01:16Z INFO  GET /health 200 2ms
2024-01-15T10:01:17Z INFO  GET /health 200 2ms
2024-01-15T10:01:18Z INFO  GET /health 200 2ms
2024-01-15T10:01:19Z ERROR AuthService  Token validation failed: TokenExpiredException for user_id=mobile_u12 device=iPhone
2024-01-15T10:01:20Z DEBUG DB          SELECT * FROM sessions WHERE user_id='mobile_u12' LIMIT 1 — 0 rows
2024-01-15T10:01:21Z INFO  POST /api/refresh 401 12ms
2024-01-15T10:01:22Z INFO  POST /api/refresh 401 11ms
2024-01-15T10:01:23Z INFO  POST /api/refresh 401 13ms
2024-01-15T10:02:00Z INFO  GET /health 200 2ms
2024-01-15T10:02:01Z INFO  GET /health 200 2ms
2024-01-15T10:02:02Z INFO  GET /health 200 3ms
2024-01-15T10:02:03Z ERROR AuthService  Token validation failed: TokenExpiredException for user_id=mobile_u55 device=iPad
2024-01-15T10:02:04Z WARN  MobileSync  Push notification failed for device_token=abc123, reason=invalid_token
2024-01-15T10:02:05Z INFO  GET /health 200 2ms
""",
            "latency_mode": "balanced",
            "sensitivity": "low",
            "tenant_id": "demo-team",
        },
    },

    # ── 2. Code review ─────────────────────────────────────────────────────────
    {
        "label": "🟡 DEMO 2 — Code Review (shows code-aware slicing)",
        "endpoint": "/complete",
        "payload": {
            "task": "code",
            "source_type": "code",
            "query": "Is there a SQL injection risk in the user lookup function?",
            "context": """
import os
import hashlib

# Utility helpers — not relevant to query
def format_date(ts):
    from datetime import datetime
    return datetime.fromtimestamp(ts).strftime('%Y-%m-%d')

def slugify(text):
    return text.lower().replace(' ', '-')

def validate_email(email):
    import re
    return bool(re.match(r'^[^@]+@[^@]+\\.[^@]+$', email))

# ---- THE IMPORTANT FUNCTION ----
def get_user_by_username(username, db_conn):
    # WARNING: raw string interpolation — vulnerable to SQL injection
    query = f"SELECT * FROM users WHERE username = '{username}'"
    cursor = db_conn.cursor()
    cursor.execute(query)
    return cursor.fetchone()

def get_user_by_id(user_id, db_conn):
    # Parameterised — safe
    query = "SELECT * FROM users WHERE id = ?"
    cursor = db_conn.cursor()
    cursor.execute(query, (user_id,))
    return cursor.fetchone()

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def check_password(plain, hashed):
    return hash_password(plain) == hashed

# Unrelated config loader
def load_config(path):
    import json
    with open(path) as f:
        return json.load(f)
""",
            "latency_mode": "balanced",
            "sensitivity": "low",
            "tenant_id": "demo-team",
        },
    },

    # ── 3. Document Q&A (section splitting) ────────────────────────────────────
    {
        "label": "🟢 DEMO 3 — Document Q&A (section-aware splitting)",
        "endpoint": "/complete",
        "payload": {
            "task": "qa",
            "source_type": "document",
            "query": "What is the refund policy for digital products?",
            "context": """
# Company Policies and Procedures Manual — v4.2

## 1. Introduction
This document covers all company policies. Please read it in full.
All employees are expected to comply with the policies herein.

## 2. Working Hours
Standard working hours are 9am–6pm Monday to Friday.
Flexible working requests can be submitted to HR.

## 3. Refund Policy
### 3.1 Physical Products
Customers may return physical products within 30 days of purchase.
Items must be in original packaging and unused condition.

### 3.2 Digital Products
Digital products (software licenses, e-books, downloadable content)
are non-refundable once the download link has been accessed.
Exceptions apply if the product is found to be defective or
materially different from its description. In such cases, a full
refund will be issued within 5 business days.

### 3.3 Subscription Services
Monthly subscriptions may be cancelled at any time. No partial refunds
are issued for the remainder of the billing period.

## 4. Employee Benefits
Health insurance, dental, and vision are covered at 80%.

## 5. Code of Conduct
Treat all colleagues with respect and professionalism.

© 2024 ACME Corp. All rights reserved. Confidential.
""",
            "latency_mode": "fast",
            "sensitivity": "low",
            "tenant_id": "demo-team",
        },
    },

    # ── 4. Optimize only — no LLM call, pure compression preview ──────────────
    {
        "label": "🔵 DEMO 4 — Optimize only (see compression stats, no API cost)",
        "endpoint": "/optimize",
        "payload": {
            "source_type": "logs",
            "context": "\n".join([
                f"2024-01-15T10:{m:02d}:{s:02d}Z INFO  GET /health 200 2ms"
                for m in range(5) for s in range(60)
            ] + [
                "2024-01-15T10:05:01Z ERROR PaymentService Charge failed for order_id=ORD-9901: card_declined",
                "2024-01-15T10:05:02Z ERROR PaymentService Charge failed for order_id=ORD-9902: card_declined",
                "2024-01-15T10:05:03Z ERROR PaymentService Charge failed for order_id=ORD-9903: insufficient_funds",
                "2024-01-15T10:05:04Z WARN  RetryQueue  Enqueuing retry for order_id=ORD-9901 attempt=1/3",
            ]),
            "query": "why are payments failing",
            "token_budget": 1024,
        },
    },

    # ── 5. Evaluate — score context quality without calling LLM ───────────────
    {
        "label": "🟣 DEMO 5 — Evaluate context quality (answerability scoring)",
        "endpoint": "/evaluate",
        "payload": {
            "query": "What caused the TokenExpiredException and which users were affected?",
            "context": """
2024-01-15T10:01:12Z ERROR AuthService Token validation failed: TokenExpiredException for user_id=mobile_u99
2024-01-15T10:01:13Z WARN  SessionStore Stale session found for user_id=mobile_u99, created_at=2024-01-14
Mobile session tokens expire after 24 hours. Users must re-authenticate via /api/refresh.
""",
            "answer": "The TokenExpiredException was caused by mobile session tokens expiring after 24 hours. Affected users include mobile_u99 and others who had not refreshed their tokens.",
        },
    },
]


# ─── Runner ────────────────────────────────────────────────────────────────────

def print_separator():
    print("\n" + "═" * 70)

def print_response(label: str, endpoint: str, resp: dict, elapsed: float):
    print(f"\n{'─' * 70}")
    print(f"  {label}")
    print(f"{'─' * 70}")

    if endpoint == "/complete":
        tm = resp.get("token_metrics", {})
        raw = tm.get("raw_tokens", 0)
        opt = tm.get("optimized_tokens", 0)
        ratio = tm.get("compression_ratio", 0)
        cost = tm.get("estimated_cost_usd", 0)
        provider = resp.get("provider_used", "?")
        model = resp.get("model_used", "?")
        sl = resp.get("stage_latency", {})

        print(f"\n  📊 TOKEN SAVINGS")
        print(f"     Raw context tokens    : {raw:,}")
        print(f"     Sent to API (optimized): {opt:,}")
        print(f"     Tokens saved           : {raw - opt:,}  ({ratio*100:.1f}% compression)")
        print(f"     Estimated cost         : ${cost:.6f}")
        print(f"\n  🔀 ROUTING")
        print(f"     Provider : {provider}")
        print(f"     Model    : {model}")
        print(f"     Fallback : {resp.get('fallback_used', False)}")
        print(f"\n  ⏱  LATENCY BREAKDOWN")
        for stage, ms in (sl or {}).items():
            bar = "█" * int(ms / 50)
            print(f"     {stage:<22}: {ms:>7.1f} ms  {bar}")
        print(f"     Wall clock             : {elapsed*1000:.0f} ms")

        evidence = resp.get("evidence_map", [])
        if evidence:
            print(f"\n  🔍 EVIDENCE MAP ({len(evidence)} chunks)")
            for e in evidence[:3]:
                print(f"     [{e.get('relevance_score', 0):.2f}] {e.get('excerpt', '')[:80]}")

        print(f"\n  💬 ANSWER")
        answer = resp.get("answer", "")
        for line in answer[:500].split("\n"):
            print(f"     {line}")
        if len(answer) > 500:
            print(f"     ... [{len(answer)-500} more chars]")

    elif endpoint == "/optimize":
        tm = resp.get("token_metrics", {})
        raw = tm.get("raw_tokens", 0)
        opt = tm.get("optimized_tokens", 0)
        ratio = tm.get("compression_ratio", 0)
        print(f"\n  📊 COMPRESSION RESULT (no LLM call — pure optimization)")
        print(f"     Raw tokens             : {raw:,}")
        print(f"     Optimized tokens       : {opt:,}")
        print(f"     Reduction              : {ratio*100:.1f}%")
        print(f"     Wall clock             : {elapsed*1000:.0f} ms")
        ctx = resp.get("optimized_context", "")
        print(f"\n  📄 OPTIMIZED CONTEXT PREVIEW")
        for line in ctx[:600].split("\n"):
            print(f"     {line}")

    elif endpoint == "/evaluate":
        print(f"\n  📊 ANSWERABILITY SCORES")
        print(f"     Relevance   : {resp.get('relevance_score', 0):.2f} / 1.00")
        print(f"     Faithfulness: {resp.get('faithfulness_score', 0):.2f} / 1.00")
        print(f"     Completeness: {resp.get('completeness_score', 0):.2f} / 1.00")
        print(f"     Overall     : {resp.get('overall_score', 0):.2f} / 1.00")
        print(f"     Reasoning   : {resp.get('reasoning', '')}")
        print(f"     Wall clock  : {elapsed*1000:.0f} ms")


async def run_demo():
    print_separator()
    print("  🧠 LLM Context & Routing Gateway — Live Demo")
    print(f"  Gateway: {GATEWAY}")
    print("═" * 70)

    # Check gateway is up
    async with httpx.AsyncClient(timeout=10) as client:
        try:
            r = await client.get(f"{GATEWAY}/health")
            h = r.json()
            print(f"\n  ✅ Gateway is UP  — status={h['status']}  version={h.get('version','?')}")
            checks = h.get("checks", {})
            redis_ok = checks.get("redis", "degraded")
            db_ok = checks.get("database", "degraded")
            print(f"     Redis   : {redis_ok}  {'✅' if redis_ok == 'ok' else '⚠️  (degraded — no caching, fine for demo)'}")
            print(f"     Database: {db_ok}  {'✅' if db_ok == 'ok' else '⚠️  (degraded — no audit log, fine for demo)'}")
        except Exception as e:
            print(f"\n  ❌ Cannot reach gateway at {GATEWAY}")
            print(f"     Error: {e}")
            print(f"\n  ▶  Start the gateway first:")
            print(f"     uvicorn app.main:app --port 8001 --reload")
            return

    # Run each demo
    async with httpx.AsyncClient(timeout=60) as client:
        for demo in DEMOS:
            print_separator()
            print(f"\n  {demo['label']}")

            t0 = time.monotonic()
            try:
                r = await client.post(
                    f"{GATEWAY}{demo['endpoint']}",
                    json=demo["payload"],
                )
                elapsed = time.monotonic() - t0
                if r.status_code == 200:
                    print_response(demo["label"], demo["endpoint"], r.json(), elapsed)
                else:
                    print(f"\n  ❌ HTTP {r.status_code}")
                    print(f"     {r.text[:500]}")
            except Exception as e:
                elapsed = time.monotonic() - t0
                print(f"\n  ❌ Request failed after {elapsed*1000:.0f}ms: {e}")

    print_separator()
    print("\n  ✅ Demo complete!")
    print("\n  📌 Next steps for the team:")
    print("     1. Open Swagger UI  →  http://localhost:8001/docs")
    print("     2. Try your own logs/code by editing demo.py payloads")
    print("     3. Change sensitivity='high' to force local Ollama routing")
    print("     4. Hit /v1/metrics to see cumulative token savings")
    print_separator()


if __name__ == "__main__":
    asyncio.run(run_demo())
