"""
Shared pytest fixtures.
"""

from __future__ import annotations

import os
from typing import AsyncGenerator

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

# Set test environment BEFORE importing app modules
os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./test.db")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/1")
os.environ.setdefault("AUTH_ENABLED", "false")
os.environ.setdefault("AUDIT_LOG_ENABLED", "false")
os.environ.setdefault("CACHE_ENABLED", "false")
os.environ.setdefault("PII_REDACTION_ENABLED", "true")
os.environ.setdefault("OTLP_ENABLED", "false")


@pytest.fixture(scope="session")
def anyio_backend():
    return "asyncio"


@pytest.fixture
def mock_cache():
    from tests.mocks.provider_mocks import MockRedisCache
    return MockRedisCache()


@pytest.fixture
def mock_provider():
    from tests.mocks.provider_mocks import MockLLMProvider
    return MockLLMProvider(
        provider_name="mock",
        response_content="The login fails because the session token is invalid.",
        input_tokens=150,
        output_tokens=25,
    )


@pytest.fixture
def sample_logs() -> str:
    return """2024-01-15T10:30:00Z INFO [auth-service] User login attempt: userId=alice@example.com
2024-01-15T10:30:01Z ERROR [auth-service] Session token validation failed: token=abc123 error=TokenExpired
2024-01-15T10:30:01Z ERROR [auth-service] Session token validation failed: token=abc123 error=TokenExpired
2024-01-15T10:30:01Z ERROR [auth-service] Session token validation failed: token=abc123 error=TokenExpired
2024-01-15T10:30:02Z INFO [auth-service] Retrying token refresh for userId=alice@example.com
2024-01-15T10:30:03Z ERROR [auth-service] Token refresh failed: 401 Unauthorized
2024-01-15T10:30:03Z WARN [api-gateway] Request failed with status 401 for path=/api/mobile/login
2024-01-15T10:30:04Z INFO [health-check] GET /health 200 OK
2024-01-15T10:30:04Z INFO [health-check] GET /health 200 OK
2024-01-15T10:30:05Z ERROR [auth-service] Max retry attempts exceeded for userId=alice@example.com
"""


@pytest.fixture
def sample_code() -> str:
    return '''
import os
import sys
from typing import Optional

# Unused import
import json

def authenticate_user(username: str, password: str) -> Optional[dict]:
    """Authenticate a user against the database."""
    # Hash password
    hashed = hash_password(password)
    user = db.query(User).filter_by(username=username).first()
    if not user:
        return None
    if user.password_hash != hashed:
        return None
    return {"id": user.id, "username": username}

def hash_password(password: str) -> str:
    # Simple hash for demonstration
    import hashlib
    return hashlib.sha256(password.encode()).hexdigest()

def get_user_profile(user_id: int) -> dict:
    """Get user profile data."""
    user = db.query(User).filter_by(id=user_id).first()
    return {"id": user.id, "name": user.name, "email": user.email}
'''


@pytest.fixture
def sample_json() -> str:
    import json
    data = {
        "users": [
            {"id": 1, "email": "alice@example.com", "status": "active", "last_login": "2024-01-15"},
            {"id": 2, "email": "bob@example.com", "status": "inactive", "last_login": "2023-12-01"},
            {"id": 3, "email": "carol@example.com", "status": "active", "last_login": "2024-01-14"},
        ],
        "metadata": {
            "total": 3,
            "page": 1,
            "per_page": 10,
        },
        "error": None,
    }
    return json.dumps(data, indent=2)


@pytest.fixture
def sample_chat() -> str:
    return """user: Hi, I'm having trouble logging in on my mobile device.
assistant: I'm sorry to hear that. Can you tell me what error message you're seeing?
user: It says "Session expired" even though I just logged in.
assistant: That's a common issue. Let me check a few things. What device and OS version are you using?
user: iPhone 14, iOS 17.2
assistant: Thanks. The issue might be related to the iOS 17.2 background app refresh settings. Let me look up the known issues.
user: Okay, but this started happening only after the latest app update.
assistant: That's very helpful context. There was a bug introduced in v2.4.1 that affects token refresh on iOS 17+. We have a fix in v2.4.2.
user: When will that be available?
assistant: The v2.4.2 update is currently in App Store review and should be available within 24-48 hours.
"""


@pytest_asyncio.fixture
async def app() -> FastAPI:
    """Create test FastAPI app instance."""
    from unittest.mock import AsyncMock, patch
    from tests.mocks.provider_mocks import MockRedisCache

    mock_cache = MockRedisCache()

    with patch("app.dependencies.get_redis_cache", return_value=mock_cache):
        from app.main import create_app
        application = create_app()
        return application


@pytest_asyncio.fixture
async def client(app: FastAPI) -> AsyncGenerator[AsyncClient, None]:
    """Async HTTP test client."""
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as ac:
        yield ac
