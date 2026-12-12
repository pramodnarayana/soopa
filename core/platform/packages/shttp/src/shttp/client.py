"""Async HTTP client with connection pooling, SSRF protection, and resilience."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from types import TracebackType

import httpcore
import httpx

from .auth import BearerTokenProvider
from .policy import HttpResponsePolicy, PassThroughPolicy
from .resilience import HttpBackoffHandler
from .security import get_pinned_ips_for_host, ssrf_safe_context
from .types import FormData, HttpRequest, JsonValue, QueryParams

DEFAULT_LIMITS = httpx.Limits(
    max_keepalive_connections=20,
    max_connections=100,
    keepalive_expiry=30.0,
)
DEFAULT_TIMEOUT = httpx.Timeout(30.0, connect=10.0)


class _SsrfPinnedNetworkBackend(httpcore.AnyIOBackend):
    """Applies active `ssrf_safe_context` IP pinning during async TCP connection setup.

    `asyncio.loop.getaddrinfo` executes in a threadpool without copying `ContextVar` state
    and `uvloop` resolves via libuv directly, bypassing `socket.getaddrinfo` monkeypatches.
    Pinning the remote host here preserves `Host` headers and TLS SNI `server_hostname`.
    """

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        pinned_ips = get_pinned_ips_for_host(host)
        if not pinned_ips:
            return await super().connect_tcp(
                host,
                port,
                timeout=timeout,
                local_address=local_address,
                socket_options=socket_options,
            )

        for pinned_ip in pinned_ips[:-1]:
            try:
                return await super().connect_tcp(
                    pinned_ip,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout):
                continue
        return await super().connect_tcp(
            pinned_ips[-1],
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )


class _SsrfPinnedTransport(httpx.AsyncHTTPTransport):
    """HTTPX async transport configured with `_SsrfPinnedNetworkBackend`."""

    def __init__(
        self,
        *,
        limits: httpx.Limits = DEFAULT_LIMITS,
        trust_env: bool = False,
    ) -> None:
        super().__init__(limits=limits, trust_env=trust_env)
        if isinstance(self._pool, httpcore.AsyncConnectionPool):
            self._pool._network_backend = _SsrfPinnedNetworkBackend()


def create_http_client(
    limits: httpx.Limits = DEFAULT_LIMITS,
    timeout: httpx.Timeout | float = DEFAULT_TIMEOUT,
    follow_redirects: bool = False,
    headers: Mapping[str, str] | None = None,
) -> httpx.AsyncClient:
    """Factory creating an AsyncClient with connection pooling defaults and SSRF DNS pinning."""
    return httpx.AsyncClient(
        limits=limits,
        timeout=timeout,
        follow_redirects=follow_redirects,
        headers=headers,
        transport=_SsrfPinnedTransport(limits=limits),
    )


class HttpClient:
    """High-level async HTTP client providing SSRF protection, connection pooling, and backoff resilience."""

    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        backoff_handler: HttpBackoffHandler | None = None,
        allow_private_ips: bool = False,
        response_policy: HttpResponsePolicy | None = None,
        *,
        base_url: str | None = None,
        token_provider: BearerTokenProvider | None = None,
        default_headers: Mapping[str, str] | None = None,
    ) -> None:
        if client is not None and client.follow_redirects:
            raise ValueError(
                "Injected httpx.AsyncClient must have follow_redirects=False to prevent SSRF bypass via redirects."
            )
        if base_url is not None:
            normalized_base = base_url.rstrip("/")
            if not normalized_base.startswith(("http://", "https://")):
                raise ValueError("HttpClient base_url must use HTTP or HTTPS scheme")
            self._base_url: str | None = normalized_base
        else:
            self._base_url = None
        self._client = client or create_http_client()
        self._backoff_handler = backoff_handler or HttpBackoffHandler()
        self._allow_private_ips = allow_private_ips
        self._response_policy = response_policy or PassThroughPolicy()
        self._owns_client = client is None
        self._token_provider = token_provider
        self._default_headers: dict[str, str] = dict(default_headers) if default_headers else {}
        self._auth_transport: HttpClient | None = (
            HttpClient(
                client=self._client,
                backoff_handler=self._backoff_handler,
                allow_private_ips=self._allow_private_ips,
            )
            if token_provider is not None
            else None
        )

    def _resolve_url(self, url: str) -> str:
        if url.startswith(("http://", "https://")):
            return url
        if self._base_url is not None:
            return f"{self._base_url}/{url.lstrip('/')}" if url else self._base_url
        return url

    @property
    def raw_client(self) -> httpx.AsyncClient:
        return self._client

    @property
    def response_policy(self) -> HttpResponsePolicy:
        return self._response_policy

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def aclose(self) -> None:
        await self.close()

    async def __aenter__(self) -> HttpClient:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await self.close()

    async def send(
        self,
        request: HttpRequest,
        *,
        allow_private_ips: bool | None = None,
        policy: HttpResponsePolicy | None = None,
    ) -> httpx.Response:
        """Executes a strongly-typed HttpRequest command object."""
        return await self.request(
            method=request.method,
            url=request.url,
            headers=request.headers,
            params=request.params,
            data=request.data,
            content=request.content,
            json=request.json,
            timeout=request.timeout,
            allow_private_ips=allow_private_ips,
            policy=policy,
        )

    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: QueryParams | None = None,
        data: FormData | None = None,
        content: bytes | None = None,
        json: JsonValue | None = None,
        timeout: float | httpx.Timeout | None = None,
        allow_private_ips: bool | None = None,
        policy: HttpResponsePolicy | None = None,
    ) -> httpx.Response:
        """Executes an HTTP request wrapped in SSRF IP pinning, transient backoff retries, and response policy."""
        resolved_url = self._resolve_url(url)
        check_private = self._allow_private_ips if allow_private_ips is None else allow_private_ips
        effective_policy = policy or self._response_policy
        effective_timeout = timeout if timeout is not None else httpx.USE_CLIENT_DEFAULT

        merged_headers = httpx.Headers()
        for header_name, header_value in self._default_headers.items():
            merged_headers[header_name] = header_value
        if self._token_provider is not None and self._auth_transport is not None:
            access_token = await self._token_provider.get_access_token(self._auth_transport)
            merged_headers["Authorization"] = f"Bearer {access_token}"
        if headers is not None:
            for header_name, header_value in headers.items():
                merged_headers[header_name] = header_value
        effective_headers: httpx.Headers | None = (
            merged_headers if len(merged_headers) > 0 else None
        )

        with ssrf_safe_context(resolved_url, allow_private_ips=check_private):
            response = await self._backoff_handler.execute(
                lambda: self._client.request(
                    method=method,
                    url=resolved_url,
                    headers=effective_headers,
                    params=params,
                    data=data,
                    content=content,
                    json=json,
                    timeout=effective_timeout,
                ),
                url=resolved_url,
                method=method,
            )

        return effective_policy.handle_response(response)

    async def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: QueryParams | None = None,
        timeout: float | httpx.Timeout | None = None,
        allow_private_ips: bool | None = None,
        policy: HttpResponsePolicy | None = None,
    ) -> httpx.Response:
        return await self.request(
            "GET",
            url,
            headers=headers,
            params=params,
            timeout=timeout,
            allow_private_ips=allow_private_ips,
            policy=policy,
        )

    async def post(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: QueryParams | None = None,
        data: FormData | None = None,
        content: bytes | None = None,
        json: JsonValue | None = None,
        timeout: float | httpx.Timeout | None = None,
        allow_private_ips: bool | None = None,
        policy: HttpResponsePolicy | None = None,
    ) -> httpx.Response:
        return await self.request(
            "POST",
            url,
            headers=headers,
            params=params,
            data=data,
            content=content,
            json=json,
            timeout=timeout,
            allow_private_ips=allow_private_ips,
            policy=policy,
        )

    async def put(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: QueryParams | None = None,
        data: FormData | None = None,
        content: bytes | None = None,
        json: JsonValue | None = None,
        timeout: float | httpx.Timeout | None = None,
        allow_private_ips: bool | None = None,
        policy: HttpResponsePolicy | None = None,
    ) -> httpx.Response:
        return await self.request(
            "PUT",
            url,
            headers=headers,
            params=params,
            data=data,
            content=content,
            json=json,
            timeout=timeout,
            allow_private_ips=allow_private_ips,
            policy=policy,
        )

    async def delete(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: QueryParams | None = None,
        timeout: float | httpx.Timeout | None = None,
        allow_private_ips: bool | None = None,
        policy: HttpResponsePolicy | None = None,
    ) -> httpx.Response:
        return await self.request(
            "DELETE",
            url,
            headers=headers,
            params=params,
            timeout=timeout,
            allow_private_ips=allow_private_ips,
            policy=policy,
        )

    async def patch(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        params: QueryParams | None = None,
        data: FormData | None = None,
        content: bytes | None = None,
        json: JsonValue | None = None,
        timeout: float | httpx.Timeout | None = None,
        allow_private_ips: bool | None = None,
        policy: HttpResponsePolicy | None = None,
    ) -> httpx.Response:
        return await self.request(
            "PATCH",
            url,
            headers=headers,
            params=params,
            data=data,
            content=content,
            json=json,
            timeout=timeout,
            allow_private_ips=allow_private_ips,
            policy=policy,
        )
