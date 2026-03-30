"""
Locust load test for the LLM Gateway.
Run: locust -f tests/load/locustfile.py --host=http://localhost:8000

Scenarios:
- CompletionUser: realistic /v1/complete requests
- OptimizeUser: high-frequency /v1/optimize requests (no LLM call)
- EvaluateUser: answerability checks
- HealthCheckUser: background health polling
"""

from __future__ import annotations

import json
import random

from locust import HttpUser, between, task

SAMPLE_LOGS = """
2024-01-15T10:30:00Z INFO [auth-service] User login attempt: userId=test@example.com
2024-01-15T10:30:01Z ERROR [auth-service] Session token validation failed: TokenExpired
2024-01-15T10:30:02Z ERROR [auth-service] Token refresh failed: 401 Unauthorized
2024-01-15T10:30:03Z WARN [api-gateway] Request failed status=401 path=/api/mobile/login
2024-01-15T10:30:04Z ERROR [auth-service] Max retry attempts exceeded
"""

SAMPLE_CODE = """
def authenticate_user(username: str, password: str):
    user = db.query(User).filter_by(username=username).first()
    if not user:
        return None
    if user.password_hash != hash_password(password):
        return None
    return generate_session_token(user.id)

def generate_session_token(user_id: int) -> str:
    import secrets
    token = secrets.token_hex(32)
    cache.set(f'session:{token}', user_id, ttl=86400)
    return token
"""

QUERIES = [
    "why does login fail on mobile",
    "what causes the token to expire",
    "debug the authentication error",
    "summarize the error patterns",
    "what is the root cause of 401 errors",
]


class CompletionUser(HttpUser):
    """
    Simulates a typical application calling /v1/complete.
    Use this to measure end-to-end latency and throughput.
    Note: requires a running gateway with valid API keys or mock providers.
    """
    wait_time = between(1, 3)
    weight = 3

    @task(5)
    def complete_logs_query(self):
        query = random.choice(QUERIES)
        payload = {
            "task": "debug",
            "source_type": "logs",
            "query": query,
            "context": SAMPLE_LOGS,
            "latency_mode": "balanced",
            "sensitivity": "medium",
            "temperature": 0.0,
            "max_tokens": 512,
        }
        with self.client.post(
            "/v1/complete",
            json=payload,
            headers={"Content-Type": "application/json"},
            catch_response=True,
            name="/v1/complete [logs]",
        ) as response:
            if response.status_code == 200:
                data = response.json()
                if not data.get("answer"):
                    response.failure("Empty answer in response")
                else:
                    response.success()
            elif response.status_code in (422, 429):
                response.success()  # Expected failures
            else:
                response.failure(f"Unexpected status {response.status_code}")

    @task(2)
    def complete_code_query(self):
        payload = {
            "task": "code",
            "source_type": "code",
            "query": "explain how authentication works",
            "context": SAMPLE_CODE,
            "latency_mode": "fast",
            "sensitivity": "low",
        }
        with self.client.post(
            "/v1/complete",
            json=payload,
            catch_response=True,
            name="/v1/complete [code]",
        ) as response:
            if response.status_code in (200, 422, 429, 502):
                response.success()
            else:
                response.failure(f"Unexpected status {response.status_code}")


class OptimizeUser(HttpUser):
    """
    High-frequency optimization requests (no LLM call — much faster).
    Use to test optimization throughput.
    """
    wait_time = between(0.1, 0.5)
    weight = 5

    @task
    def optimize_context(self):
        payload = {
            "task": "debug",
            "source_type": "logs",
            "query": random.choice(QUERIES),
            "context": SAMPLE_LOGS * random.randint(1, 3),
        }
        with self.client.post(
            "/v1/optimize",
            json=payload,
            catch_response=True,
            name="/v1/optimize",
        ) as response:
            if response.status_code == 200:
                data = response.json()
                tm = data.get("token_metrics", {})
                if tm.get("optimized_tokens", 0) > tm.get("raw_tokens", 0) * 1.2:
                    response.failure("Optimization increased token count unexpectedly")
                else:
                    response.success()
            else:
                response.failure(f"Status {response.status_code}")


class EvaluateUser(HttpUser):
    """Tests the answerability evaluation endpoint."""
    wait_time = between(0.5, 2)
    weight = 2

    @task
    def evaluate_answerability(self):
        payload = {
            "query": random.choice(QUERIES),
            "context": SAMPLE_LOGS,
        }
        with self.client.post(
            "/v1/evaluate",
            json=payload,
            catch_response=True,
            name="/v1/evaluate",
        ) as response:
            if response.status_code == 200:
                data = response.json()
                confidence = data.get("confidence", -1)
                if not 0.0 <= confidence <= 1.0:
                    response.failure(f"Invalid confidence: {confidence}")
                else:
                    response.success()
            else:
                response.failure(f"Status {response.status_code}")


class HealthCheckUser(HttpUser):
    """Background health polling — represents monitoring systems."""
    wait_time = between(5, 10)
    weight = 1

    @task
    def health_check(self):
        with self.client.get(
            "/v1/health",
            catch_response=True,
            name="/v1/health",
        ) as response:
            if response.status_code == 200:
                response.success()
            else:
                response.failure(f"Health check failed: {response.status_code}")

    @task
    def metrics_check(self):
        with self.client.get(
            "/v1/metrics",
            catch_response=True,
            name="/v1/metrics",
        ) as response:
            if response.status_code == 200:
                response.success()
            else:
                response.failure(f"Metrics check failed: {response.status_code}")
