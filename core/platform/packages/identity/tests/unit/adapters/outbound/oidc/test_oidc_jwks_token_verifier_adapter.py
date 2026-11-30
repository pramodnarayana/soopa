"""Unit tests for OidcJwksTokenVerifierAdapter TTL & in-place key rotation recovery."""

from __future__ import annotations

import json
import time

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from shttp import HttpClient

from identity.adapters.outbound.oidc.oidc_jwks_token_verifier_adapter import (
    OidcJwksTokenVerifierAdapter,
    OidcTokenVerifierOptions,
)

_ISSUER = "http://localhost:8080"
_JWKS_URI = "http://localhost:8080/.well-known/jwks"
_KID = "cert-built-in"


def _generate_rsa_keypair() -> tuple[rsa.RSAPrivateKey, dict[str, object]]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk_dict = json.loads(RSAAlgorithm.to_jwk(private_key.public_key()))
    jwk_dict["kid"] = _KID
    jwk_dict["use"] = "sig"
    jwk_dict["alg"] = "RS256"
    return private_key, jwk_dict


def _sign_token(private_key: rsa.RSAPrivateKey, *, sub: str = "usr_1") -> str:
    now = int(time.time())
    return jwt.encode(
        {
            "sub": sub,
            "iss": _ISSUER,
            "aud": "ucp-web",
            "iat": now,
            "exp": now + 300,
        },
        private_key,
        algorithm="RS256",
        headers={"kid": _KID},
    )


class _JwksMockServer:
    def __init__(self, initial_jwk: dict[str, object]) -> None:
        self.current_jwk = initial_jwk
        self.fetch_count = 0

    def build_client(self) -> HttpClient:
        def _handler(request: httpx.Request) -> httpx.Response:
            _ = request
            self.fetch_count += 1
            return httpx.Response(200, json={"keys": [self.current_jwk]})

        return HttpClient(
            httpx.AsyncClient(transport=httpx.MockTransport(_handler)),
            allow_private_ips=True,
        )


@pytest.mark.asyncio
async def test_verify_recovers_after_in_place_kid_key_rotation() -> None:
    key_v1, jwk_v1 = _generate_rsa_keypair()
    key_v2, jwk_v2 = _generate_rsa_keypair()
    jwks_server = _JwksMockServer(jwk_v1)

    verifier = OidcJwksTokenVerifierAdapter(
        options=OidcTokenVerifierOptions(
            default_issuer=_ISSUER,
            default_jwks_uri=_JWKS_URI,
            default_audiences=("ucp-web",),
            jwks_cache_ttl_seconds=300.0,
            jwks_refresh_cooldown_seconds=0.0,
        ),
        http_client=jwks_server.build_client(),
    )

    first = await verifier.verify(_sign_token(key_v1))
    assert first.is_ok
    assert jwks_server.fetch_count == 1

    # Simulate Casdoor bootstrap/reset rotating `cert-built-in` in-place under the SAME kid
    jwks_server.current_jwk = jwk_v2
    second = await verifier.verify(_sign_token(key_v2))
    assert second.is_ok
    assert second.unwrap().sub == "usr_1"
    assert jwks_server.fetch_count == 2


@pytest.mark.asyncio
async def test_verify_respects_refresh_cooldown_against_forged_signatures() -> None:
    key_real, jwk_real = _generate_rsa_keypair()
    key_attacker, _ = _generate_rsa_keypair()
    jwks_server = _JwksMockServer(jwk_real)

    verifier = OidcJwksTokenVerifierAdapter(
        options=OidcTokenVerifierOptions(
            default_issuer=_ISSUER,
            default_jwks_uri=_JWKS_URI,
            default_audiences=("ucp-web",),
            jwks_cache_ttl_seconds=300.0,
            jwks_refresh_cooldown_seconds=60.0,
        ),
        http_client=jwks_server.build_client(),
    )

    assert (await verifier.verify(_sign_token(key_real))).is_ok
    assert jwks_server.fetch_count == 1

    # Attacker floods tokens signed with a bogus key; cooldown prevents JWKS endpoint flooding
    for _ in range(5):
        forged = await verifier.verify(_sign_token(key_attacker))
        assert forged.is_err
    assert jwks_server.fetch_count == 1


@pytest.mark.asyncio
async def test_verify_refreshes_jwks_after_ttl_expiry() -> None:
    key_v1, jwk_v1 = _generate_rsa_keypair()
    jwks_server = _JwksMockServer(jwk_v1)

    verifier = OidcJwksTokenVerifierAdapter(
        options=OidcTokenVerifierOptions(
            default_issuer=_ISSUER,
            default_jwks_uri=_JWKS_URI,
            default_audiences=("ucp-web",),
            jwks_cache_ttl_seconds=0.001,
            jwks_refresh_cooldown_seconds=60.0,
        ),
        http_client=jwks_server.build_client(),
    )

    assert (await verifier.verify(_sign_token(key_v1))).is_ok
    assert jwks_server.fetch_count == 1

    time.sleep(0.01)
    assert (await verifier.verify(_sign_token(key_v1))).is_ok
    assert jwks_server.fetch_count == 2
