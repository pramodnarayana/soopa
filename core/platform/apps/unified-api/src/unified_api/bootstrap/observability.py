"""
Observability Bootstrap for the Unified API Shell.

Configures OpenTelemetry Tracing, OTel Metrics, Structlog JSON Logging, and ASGI span middleware
at the composition root using the shared `observability` package.
"""

import os

from fastapi import FastAPI
from observability import ObservabilityProvider, OtelTracer
from opentelemetry.instrumentation.asgi import OpenTelemetryMiddleware


def setup_observability(app: FastAPI, *, service_name: str = "soopa-unified-api") -> None:
    """Configures enterprise technical observability for Unified API & Watch Gateway containers."""
    ObservabilityProvider.auto_configure_from_env(service_name)

    tracer = ObservabilityProvider.tracer()
    if isinstance(tracer, OtelTracer):
        # Use ASGI middleware to avoid FastAPIInstrumentor OPTIONS crash with _IncludedRouter
        app.add_middleware(OpenTelemetryMiddleware, tracer_provider=tracer.trace_provider)

    ObservabilityProvider.logger(__name__).info(
        "observability_configured",
        service=service_name,
        otlp_endpoint=os.getenv("OTLP_ENDPOINT"),
    )
