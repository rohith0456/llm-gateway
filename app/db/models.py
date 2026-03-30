"""SQLAlchemy ORM models for audit and metadata."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    request_id = Column(String(64), nullable=False, index=True)
    trace_id = Column(String(64), nullable=True, index=True)
    tenant_id = Column(String(128), nullable=False, index=True)
    task_type = Column(String(32), nullable=False)
    source_type = Column(String(32), nullable=False)
    provider_used = Column(String(64), nullable=True)
    model_used = Column(String(128), nullable=True)
    raw_tokens = Column(Integer, default=0)
    optimized_tokens = Column(Integer, default=0)
    prompt_tokens = Column(Integer, default=0)
    completion_tokens = Column(Integer, default=0)
    compression_ratio = Column(Float, default=0.0)
    estimated_cost_usd = Column(Float, default=0.0)
    confidence = Column(Float, default=0.0)
    fallback_used = Column(Boolean, default=False)
    latency_total_ms = Column(Float, default=0.0)
    warnings = Column(JSONB, default=list)
    redaction_applied = Column(Boolean, default=False)
    sensitivity = Column(String(16), default="medium")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class RequestCache(Base):
    __tablename__ = "request_cache"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cache_key = Column(String(128), nullable=False, unique=True, index=True)
    tenant_id = Column(String(128), nullable=False)
    response_json = Column(JSONB, nullable=False)
    hit_count = Column(BigInteger, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=True)


class ProviderStats(Base):
    __tablename__ = "provider_stats"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    provider = Column(String(64), nullable=False, index=True)
    model = Column(String(128), nullable=False)
    date_hour = Column(DateTime(timezone=True), nullable=False, index=True)
    request_count = Column(BigInteger, default=0)
    total_input_tokens = Column(BigInteger, default=0)
    total_output_tokens = Column(BigInteger, default=0)
    total_cost_usd = Column(Float, default=0.0)
    error_count = Column(Integer, default=0)
    avg_latency_ms = Column(Float, default=0.0)
