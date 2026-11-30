"""
Layer 1 — Pure Domain Unit Tests: EDI Domain Exceptions.

All exception classes are pure Python — instantiation, message format,
hierarchy, and attribute storage.
"""

import pytest
from seedwork.utils import generate_id

from edi.domain.exceptions import (
    DomainError,
    IdempotencyConflictError,
    InvalidCertificateActionError,
    MissingCertificateError,
    OrchestrationError,
    ResourceNotFoundError,
    TraceNotFoundError,
    VaultError,
)


class TestExceptionHierarchy:
    def test_domain_error_is_base_exception(self):
        assert issubclass(DomainError, Exception)

    def test_invalid_cert_action_is_domain_error(self):
        assert issubclass(InvalidCertificateActionError, DomainError)

    def test_missing_certificate_is_domain_error(self):
        assert issubclass(MissingCertificateError, DomainError)

    def test_trace_not_found_is_domain_error(self):
        assert issubclass(TraceNotFoundError, DomainError)

    def test_idempotency_conflict_is_base_exception(self):
        assert issubclass(IdempotencyConflictError, Exception)

    def test_orchestration_error_is_base_exception(self):
        assert issubclass(OrchestrationError, Exception)

    def test_vault_error_is_base_exception(self):
        assert issubclass(VaultError, Exception)

    def test_resource_not_found_is_base_exception(self):
        assert issubclass(ResourceNotFoundError, Exception)


class TestInvalidCertificateActionError:
    def test_stores_action(self):
        err = InvalidCertificateActionError(action="delete")
        assert err.action == "delete"

    def test_message_contains_action_and_valid_options(self):
        err = InvalidCertificateActionError(action="delete")
        assert "delete" in str(err)
        assert "generate" in str(err)
        assert "upload" in str(err)


class TestTraceNotFoundError:
    def test_stores_trace_id(self):
        t_id = generate_id("sys_trc")
        err = TraceNotFoundError(trace_id=t_id)
        assert err.trace_id == t_id

    def test_message_contains_trace_id(self):
        t_id = generate_id("sys_trc")
        err = TraceNotFoundError(trace_id=t_id)
        assert t_id in str(err)

    def test_can_be_raised_and_caught(self):
        t_id = generate_id("sys_trc")
        with pytest.raises(TraceNotFoundError) as exc_info:
            raise TraceNotFoundError(trace_id=t_id)
        assert exc_info.value.trace_id == t_id


class TestSimpleExceptions:
    def test_idempotency_conflict_is_raisable(self):
        with pytest.raises(IdempotencyConflictError):
            raise IdempotencyConflictError("key already used")

    def test_orchestration_error_is_raisable(self):
        with pytest.raises(OrchestrationError):
            raise OrchestrationError("provisioning failed")

    def test_vault_error_is_raisable(self):
        with pytest.raises(VaultError):
            raise VaultError("vault unreachable")

    def test_resource_not_found_is_raisable(self):
        with pytest.raises(ResourceNotFoundError):
            raise ResourceNotFoundError("resource missing")

    def test_missing_certificate_is_raisable(self):
        with pytest.raises(MissingCertificateError):
            raise MissingCertificateError("no cert found")
