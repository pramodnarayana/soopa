"""Concrete SQLAlchemy adapters for the Soopa platform trace package."""

from __future__ import annotations

from strace.adapters.retention_repository import SqlAlchemyShardedTraceRetentionRepository
from strace.adapters.sqlalchemy_trace_repository import SqlAlchemyTraceRepository

__all__ = [
    "SqlAlchemyShardedTraceRetentionRepository",
    "SqlAlchemyTraceRepository",
]
