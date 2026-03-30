"""
OpenTelemetry setup.
Instruments FastAPI, httpx, and emits spans for each pipeline stage.
"""

from __future__ import annotations

import contextlib
from typing import Any, Generator

from app.observability.logging_config import get_logger

logger = get_logger(__name__)

_tracer = None
_otel_enabled = False


def setup_telemetry(otlp_endpoint: str, enabled: bool = True, sample_rate: float = 1.0) -> None:
    """Initialize OpenTelemetry SDK. Called once at startup."""
    global _tracer, _otel_enabled

    if not enabled:
        logger.info("otel_disabled")
        return

    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.sdk.trace.sampling import ParentBasedTrailSampler, TraceIdRatioBased

        resource = Resource.create({"service.name": "llm-gateway", "service.version": "1.0.0"})
        sampler = ParentBasedTrailSampler(root=TraceIdRatioBased(sample_rate))

        provider = TracerProvider(resource=resource, sampler=sampler)
        exporter = OTLPSpanExporter(endpoint=otlp_endpoint, insecure=True)
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)

        _tracer = trace.get_tracer("llm-gateway")
        _otel_enabled = True
        logger.info("otel_initialized", endpoint=otlp_endpoint)

    except ImportError:
        logger.warning("otel_not_available", reason="opentelemetry packages not installed")
    except Exception as exc:
        logger.error("otel_setup_failed", error=str(exc))


def instrument_fastapi(app: Any) -> None:
    """Instrument FastAPI app with OTel if available."""
    if not _otel_enabled:
        return
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        FastAPIInstrumentor.instrument_app(app)
        logger.info("otel_fastapi_instrumented")
    except Exception as exc:
        logger.warning("otel_fastapi_instrument_failed", error=str(exc))


@contextlib.contextmanager
def trace_span(name: str, attributes: dict[str, Any] | None = None) -> Generator[Any, None, None]:
    """Context manager that creates an OTel span if tracing is enabled."""
    if not _otel_enabled or _tracer is None:
        yield None
        return

    from opentelemetry import trace

    with _tracer.start_as_current_span(name) as span:
        if attributes:
            for k, v in attributes.items():
                span.set_attribute(k, str(v))
        try:
            yield span
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(trace.StatusCode.ERROR, str(exc))
            raise


def add_span_event(span: Any | None, name: str, attributes: dict[str, Any] | None = None) -> None:
    if span is not None and _otel_enabled:
        try:
            span.add_event(name, attributes=attributes or {})
        except Exception:
            pass
