"""OpenTelemetry tracing setup + trace context utilities."""
from __future__ import annotations

import logging
import uuid
from contextlib import contextmanager
from typing import Generator

logger = logging.getLogger(__name__)

try:
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    _OTEL_AVAILABLE = True
except ImportError:
    _OTEL_AVAILABLE = False

_tracer = None


def setup_tracing(service_name: str = "llm-gateway", otlp_endpoint: str = "") -> None:
    global _tracer
    if not _OTEL_AVAILABLE:
        logger.info("OpenTelemetry not installed — tracing disabled")
        return
    if not otlp_endpoint:
        logger.info("OTLP endpoint not configured — tracing disabled")
        return
    try:
        resource = Resource({"service.name": service_name})
        provider = TracerProvider(resource=resource)
        exporter = OTLPSpanExporter(endpoint=otlp_endpoint, insecure=True)
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)
        _tracer = trace.get_tracer(service_name)
        logger.info("OpenTelemetry tracing configured → %s", otlp_endpoint)
    except Exception as exc:
        logger.warning("Failed to configure tracing: %s", exc)


def new_trace_id() -> str:
    return uuid.uuid4().hex


@contextmanager
def span(name: str, trace_id: str = "") -> Generator[dict, None, None]:
    """Lightweight context manager that wraps OTEL span or is a no-op."""
    ctx: dict = {"trace_id": trace_id or new_trace_id(), "span_name": name}
    if _tracer is not None and _OTEL_AVAILABLE:
        with _tracer.start_as_current_span(name) as s:
            s.set_attribute("trace_id", ctx["trace_id"])
            yield ctx
    else:
        yield ctx
