"""
Integration tests for /v1/complete, /v1/optimize, /v1/evaluate, /v1/health, /v1/metrics.
Uses MockLLMProvider to avoid real API calls.
"""
from __future__ import annotations

import os
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./test_integration.db")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/15")
os.environ.setdefault("AUTH_ENABLED", "false")
os.environ.setdefault("OTLP_ENABLED", "false")


@pytest_asyncio.fixture(scope="module")
async def app_instance() -> FastAPI:
    from app.main import create_app
    return create_app()


@pytest_asyncio.fixture
async def client(app_instance) -> AsyncClient:
    async with AsyncClient(
        transport=ASGITransport(app=app_instance),
        base_url="http://test",
    ) as ac:
        yield ac


@pytest.fixture
def logs_context():
    return (
        "2024-01-15T10:30:00Z INFO [auth-service] User login attempt: userId=alice\n"
        "2024-01-15T10:30:01Z ERROR [auth-service] Session token validation failed: TokenExpired\n"
        "2024-01-15T10:30:01Z ERROR [auth-service] Session token validation failed: TokenExpired\n"
        "2024-01-15T10:30:02Z ERROR [auth-service] Token refresh failed: 401 Unauthorized\n"
        "2024-01-15T10:30:03Z WARN [api-gateway] Request failed status=401 path=/api/mobile/login\n"
        "2024-01-15T10:30:04Z ERROR [auth-service] Max retry attempts exceeded\n"
    )


@pytest.fixture
def complete_payload(logs_context):
    return {
        "task": "debug",
        "source_type": "logs",
        "query": "why does login fail on mobile devices",
        "context": logs_context,
        "latency_mode": "balanced",
        "sensitivity": "medium",
    }


@pytest.fixture
def optimize_payload(logs_context):
    return {
        "source_type": "logs",
        "query": "why does login fail",
        "context": logs_context,
    }


@pytest.fixture
def evaluate_payload(logs_context):
    return {
        "query": "why does the token expire",
        "context": logs_context,
        "answer": "The token expires after 24 hours due to session policy.",
    }


def _mock_provider_response(content: str = "Login fails because token is expired."):
    from app.providers.base import ProviderResponse
    return ProviderResponse(
        content=content,
        input_tokens=150,
        output_tokens=30,
        model="claude-3-5-haiku-20241022",
        provider="anthropic",
        latency_ms=100.0,
    )


class TestCompleteEndpoint:
    @pytest.mark.asyncio
    async def test_returns_200(self, client: AsyncClient, complete_payload):
        mock_resp = _mock_provider_response()
        with (
            patch("app.orchestration.pipeline.GatewayPipeline._get_cache", AsyncMock(return_value=None)),
            patch("app.orchestration.pipeline.GatewayPipeline._set_cache", AsyncMock(return_value=None)),
            patch("app.orchestration.pipeline.GatewayPipeline._write_audit", AsyncMock(return_value=None)),
            patch("app.providers.anthropic_adapter.AnthropicAdapter.send_request", AsyncMock(return_value=mock_resp)),
        ):
            response = await client.post("/v1/complete", json=complete_payload)

        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_response_has_required_fields(self, client: AsyncClient, complete_payload):
        mock_resp = _mock_provider_response()
        with (
            patch("app.orchestration.pipeline.GatewayPipeline._get_cache", AsyncMock(return_value=None)),
            patch("app.orchestration.pipeline.GatewayPipeline._set_cache", AsyncMock(return_value=None)),
            patch("app.orchestration.pipeline.GatewayPipeline._write_audit", AsyncMock(return_value=None)),
            patch("app.providers.anthropic_adapter.AnthropicAdapter.send_request", AsyncMock(return_value=mock_resp)),
        ):
            response = await client.post("/v1/complete", json=complete_payload)

        data = response.json()
        assert "answer" in data
        assert "confidence" in data
        assert "fallback_used" in data
        assert "token_metrics" in data
        assert "evidence_map" in data
        assert "warnings" in data
        assert "trace_id" in data
        tm = data["token_metrics"]
        assert "raw_tokens" in tm
        assert "optimized_tokens" in tm
        assert "compression_ratio" in tm

    @pytest.mark.asyncio
    async def test_empty_query_returns_422(self, client: AsyncClient):
        response = await client.post("/v1/complete", json={
            "query": "",
            "context": "some context",
        })
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_answer_is_not_empty(self, client: AsyncClient, complete_payload):
        mock_resp = _mock_provider_response("The session token is expired causing login failure.")
        with (
            patch("app.orchestration.pipeline.GatewayPipeline._get_cache", AsyncMock(return_value=None)),
            patch("app.orchestration.pipeline.GatewayPipeline._set_cache", AsyncMock(return_value=None)),
            patch("app.orchestration.pipeline.GatewayPipeline._write_audit", AsyncMock(return_value=None)),
            patch("app.providers.anthropic_adapter.AnthropicAdapter.send_request", AsyncMock(return_value=mock_resp)),
        ):
            response = await client.post("/v1/complete", json=complete_payload)

        assert response.status_code == 200
        assert response.json()["answer"]


class TestOptimizeEndpoint:
    @pytest.mark.asyncio
    async def test_returns_200(self, client: AsyncClient, optimize_payload):
        response = await client.post("/v1/optimize", json=optimize_payload)
        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_response_fields(self, client: AsyncClient, optimize_payload):
        response = await client.post("/v1/optimize", json=optimize_payload)
        data = response.json()
        assert "optimized_context" in data
        assert "token_metrics" in data
        assert "evidence_map" in data
        assert "warnings" in data

    @pytest.mark.asyncio
    async def test_token_metrics_valid(self, client: AsyncClient, optimize_payload):
        response = await client.post("/v1/optimize", json=optimize_payload)
        tm = response.json()["token_metrics"]
        assert tm["raw_tokens"] >= 0
        assert tm["optimized_tokens"] >= 0
        assert 0.0 <= tm["compression_ratio"] <= 1.0


class TestEvaluateEndpoint:
    @pytest.mark.asyncio
    async def test_returns_200(self, client: AsyncClient, evaluate_payload):
        response = await client.post("/v1/evaluate", json=evaluate_payload)
        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_response_schema(self, client: AsyncClient, evaluate_payload):
        response = await client.post("/v1/evaluate", json=evaluate_payload)
        data = response.json()
        assert "relevance_score" in data
        assert "faithfulness_score" in data
        assert "completeness_score" in data
        assert "overall_score" in data
        assert 0.0 <= data["overall_score"] <= 1.0

    @pytest.mark.asyncio
    async def test_unrelated_context_low_score(self, client: AsyncClient):
        response = await client.post("/v1/evaluate", json={
            "query": "why does the AuthenticationModule crash with NullPointerException",
            "context": "The weather is sunny today. Birds are chirping outside the window.",
            "answer": "AuthenticationModule throws NullPointerException.",
        })
        data = response.json()
        # Named entities (AuthenticationModule, NullPointerException) not in unrelated context
        assert data["relevance_score"] < 0.9


class TestHealthEndpoint:
    @pytest.mark.asyncio
    async def test_returns_200_or_degraded(self, client: AsyncClient):
        response = await client.get("/v1/health")
        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_response_schema(self, client: AsyncClient):
        response = await client.get("/v1/health")
        data = response.json()
        assert "status" in data
        assert "version" in data
        assert "environment" in data
        assert "checks" in data
        assert data["status"] in ("healthy", "degraded")


class TestMetricsEndpoint:
    @pytest.mark.asyncio
    async def test_returns_200(self, client: AsyncClient):
        response = await client.get("/v1/metrics")
        assert response.status_code == 200

    @pytest.mark.asyncio
    async def test_response_schema(self, client: AsyncClient):
        response = await client.get("/v1/metrics")
        data = response.json()
        assert "total_requests" in data
        assert "successful_requests" in data
        assert "cache_hits" in data
        assert "provider_breakdown" in data
