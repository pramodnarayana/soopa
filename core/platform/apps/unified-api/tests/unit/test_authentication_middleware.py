from collections.abc import Sequence

import pytest
import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from httpx import ASGITransport, AsyncClient
from identity.domain.authentication_strategy import AuthenticationStrategyPort
from identity.domain.exceptions import IdentityError, IdentityErrorCode
from identity.domain.identity_context import IdentityContext
from seedwork.domain.exceptions import Result

from unified_api.adapters.inbound.http.middleware.authentication import AuthenticationMiddleware


class FailingStrategy(AuthenticationStrategyPort):
    def can_handle(self, token: str) -> bool:
        return True

    async def authenticate(self, token: str) -> Result[IdentityContext, IdentityError]:
        return Result.fail(
            IdentityError(
                code=IdentityErrorCode.INVALID_TOKEN,
                message=token,
            )
        )


class UnprovisionedTenantStrategy(AuthenticationStrategyPort):
    def can_handle(self, token: str) -> bool:
        return True

    async def authenticate(self, token: str) -> Result[IdentityContext, IdentityError]:
        return Result.fail(
            IdentityError(
                code=IdentityErrorCode.TENANT_NOT_PROVISIONED,
                message=f"Organization '{token}' is not provisioned.",
                details={"tenant_id": token},
            )
        )


class UnlinkedIdentityStrategy(AuthenticationStrategyPort):
    def can_handle(self, token: str) -> bool:
        return True

    async def authenticate(self, token: str) -> Result[IdentityContext, IdentityError]:
        return Result.ok(
            IdentityContext(
                subject=token,
                claims={"iss": "http://localhost:8080", "email": "admin@flowwolf.io"},
            )
        )


class SuccessfulStrategy(AuthenticationStrategyPort):
    def can_handle(self, token: str) -> bool:
        return True

    async def authenticate(self, token: str) -> Result[IdentityContext, IdentityError]:
        return Result.ok(
            IdentityContext(
                subject="machine-client",
                tenant_id="ten_123",
                authorized_tenants={"ten_123"},
                claims={},
            )
        )


def create_app(strategies: Sequence[AuthenticationStrategyPort]) -> FastAPI:
    app = FastAPI()

    @app.get("/protected")
    async def protected(request: Request) -> JSONResponse:
        status_code = 200 if request.state.identity is not None else 401
        auth_error: IdentityError | None = request.state.auth_error
        return JSONResponse(
            status_code=status_code,
            content={
                "ok": status_code == 200,
                "error_code": auth_error.code.value if auth_error is not None else None,
            },
        )

    app.add_middleware(
        AuthenticationMiddleware,
        strategies=strategies,
        public_paths=frozenset(),
    )
    return app


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "token",
    [
        pytest.param("invalid-prefix", id="invalid-prefix"),
        pytest.param("sp_api_invalid-format", id="invalid-format"),
        pytest.param("sp_api_revoked-key.secret", id="revoked-key"),
    ],
)
async def test_failed_authentication_preserves_bearer_challenge(token: str) -> None:
    transport = ASGITransport(app=create_app([FailingStrategy()]))
    with structlog.testing.capture_logs() as captured:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/protected", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error_code"] == IdentityErrorCode.INVALID_TOKEN.value
    assert any(
        entry.get("event") == "auth_middleware_authentication_failed"
        and entry.get("log_level") == "error"
        and entry.get("error_code") == IdentityErrorCode.INVALID_TOKEN.value
        and entry.get("error") == token
        for entry in captured
    )


@pytest.mark.asyncio
async def test_unprovisioned_tenant_returns_403_with_structured_error_code() -> None:
    transport = ASGITransport(app=create_app([UnprovisionedTenantStrategy()]))
    with structlog.testing.capture_logs() as captured:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get(
                "/protected", headers={"Authorization": "Bearer org-missing"}
            )

    assert response.status_code == 403
    assert response.json()["error_code"] == IdentityErrorCode.TENANT_NOT_PROVISIONED.value
    assert any(
        entry.get("event") == "auth_middleware_authentication_failed"
        and entry.get("error_code") == IdentityErrorCode.TENANT_NOT_PROVISIONED.value
        for entry in captured
    )


@pytest.mark.asyncio
async def test_unlinked_identity_emits_single_structured_configuration_error() -> None:
    transport = ASGITransport(app=create_app([UnlinkedIdentityStrategy()]))
    with structlog.testing.capture_logs() as captured:
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get(
                "/protected", headers={"Authorization": "Bearer raw-idp-uuid"}
            )

    assert response.status_code == 200
    assert response.json()["error_code"] == IdentityErrorCode.IDENTITY_NOT_LINKED.value
    error_logs = [entry for entry in captured if entry.get("log_level") == "error"]
    assert len(error_logs) == 1
    assert error_logs[0]["event"] == "auth_middleware_account_configuration_error"
    assert error_logs[0]["error_code"] == IdentityErrorCode.IDENTITY_NOT_LINKED.value


@pytest.mark.asyncio
async def test_successful_authentication_is_unchanged() -> None:
    transport = ASGITransport(app=create_app([SuccessfulStrategy()]))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/protected", headers={"Authorization": "Bearer token"})

    assert response.status_code == 200
    assert response.json()["error_code"] is None
    assert "WWW-Authenticate" not in response.headers
