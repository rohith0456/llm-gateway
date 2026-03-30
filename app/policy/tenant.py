"""
Tenant isolation and per-tenant policy configuration.

In production this would load tenant config from DB.
Here we use an in-memory registry with defaults as a starting point.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.observability.logging_config import get_logger

logger = get_logger(__name__)


@dataclass
class TenantPolicy:
    tenant_id: str
    allowed_providers: set[str] = field(default_factory=lambda: {"anthropic", "openai", "gemini", "ollama"})
    blocked_providers: set[str] = field(default_factory=set)
    pii_redaction_enabled: bool = True
    audit_log_enabled: bool = True
    max_tokens_per_request: int = 100_000
    max_requests_per_minute: int = 60
    # Require sensitive data to stay local
    force_local_for_sensitivity: str = "high"
    # Custom blocked content patterns (regex)
    blocked_patterns: list[str] = field(default_factory=list)
    # Metadata
    display_name: str = ""
    contact_email: str = ""


# In-memory tenant registry (replace with DB-backed store in production)
_TENANT_REGISTRY: dict[str, TenantPolicy] = {
    "default": TenantPolicy(
        tenant_id="default",
        display_name="Default Tenant",
    ),
    "restricted": TenantPolicy(
        tenant_id="restricted",
        allowed_providers={"ollama"},  # Local only
        pii_redaction_enabled=True,
        audit_log_enabled=True,
        max_tokens_per_request=50_000,
        max_requests_per_minute=30,
        display_name="Restricted Local-Only Tenant",
    ),
}


def get_tenant_policy(tenant_id: str) -> TenantPolicy:
    """
    Return the policy for a tenant.
    Falls back to 'default' policy if tenant is unknown.
    """
    if tenant_id in _TENANT_REGISTRY:
        return _TENANT_REGISTRY[tenant_id]

    logger.warning("unknown_tenant", tenant_id=tenant_id, fallback="default")
    # Return a copy of default with the specific tenant_id
    default = _TENANT_REGISTRY["default"]
    return TenantPolicy(
        tenant_id=tenant_id,
        allowed_providers=set(default.allowed_providers),
        blocked_providers=set(default.blocked_providers),
        pii_redaction_enabled=default.pii_redaction_enabled,
        audit_log_enabled=default.audit_log_enabled,
        max_tokens_per_request=default.max_tokens_per_request,
        max_requests_per_minute=default.max_requests_per_minute,
        force_local_for_sensitivity=default.force_local_for_sensitivity,
        blocked_patterns=list(default.blocked_patterns),
    )


def register_tenant(policy: TenantPolicy) -> None:
    """Register or update a tenant policy."""
    _TENANT_REGISTRY[policy.tenant_id] = policy
    logger.info("tenant_registered", tenant_id=policy.tenant_id)


def list_tenants() -> list[str]:
    return list(_TENANT_REGISTRY.keys())
