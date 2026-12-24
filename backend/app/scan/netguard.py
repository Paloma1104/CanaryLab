"""SSRF guard for outbound requests from the hosted service (Step S2.2).

check_url resolves a visitor's URL once and refuses anything that is not a public address.
make_http_client then connects only to the address that was checked, so a second DNS answer
cannot send a request somewhere else. The CLI skips the check.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

ALLOWED_PORTS = (443, 80)
MAX_RESPONSE_BYTES = 1_000_000  # the free host has 512 MB of memory

# Not covered by ipaddress.is_global.
_ALSO_BLOCKED = [
    ipaddress.ip_network(n)
    for n in (
        "168.63.129.16/32",  # Azure's platform address, inside a public range
        # IPv6 ranges that carry an IPv4 address, which could be a private one
        "::/96",
        "::ffff:0:0/96",
        "64:ff9b::/96",
        "64:ff9b:1::/48",
        "2001::/32",
        "2002::/16",
    )
]


class BlockedAddressError(ValueError):
    """The URL is not one the hosted service may connect to."""


class ResponseTooLargeError(RuntimeError):
    """A reply that is over the size limit, or compressed so that its real size is unknown."""


@dataclass(frozen=True)
class PinnedHost:
    """A checked origin and the one address its requests may use."""

    host: str
    port: int
    ip: str


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if not ip.is_global or ip.is_multicast or ip.is_reserved:
        return False
    return not any(ip in net for net in _ALSO_BLOCKED if net.version == ip.version)


def check_url(url: str, resolve: Callable[..., Any] = socket.getaddrinfo) -> PinnedHost:
    """Return the pinned host for a public https URL, or raise BlockedAddressError."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port or 443
    except ValueError:
        raise BlockedAddressError("The URL is not valid.") from None
    if parts.scheme != "https" or not host:
        raise BlockedAddressError("The URL must start with https:// and name a host.")
    if parts.username is not None or parts.password is not None:
        raise BlockedAddressError("The URL must not contain a user name or password.")
    if port not in ALLOWED_PORTS:
        raise BlockedAddressError("Only ports 443 and 80 are allowed.")
    try:
        answers = resolve(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        answers = []
    addresses = [str(a[4][0]) for a in answers]
    if not addresses:
        raise BlockedAddressError("The host name could not be resolved.")
    if not all(_is_public(a) for a in addresses):
        raise BlockedAddressError("The host does not resolve to a public address.")
    return PinnedHost(host=host, port=port, ip=addresses[0])


class _PinnedTransport(httpx.AsyncBaseTransport):
    """Connects to the pinned address, keeping the host name for Host and the certificate."""

    def __init__(self, pinned: PinnedHost) -> None:
        self._pinned = pinned
        self._inner = httpx.AsyncHTTPTransport(trust_env=False)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url, pinned = request.url, self._pinned
        if (url.scheme, url.host, url.port or 443) != ("https", pinned.host, pinned.port):
            raise BlockedAddressError("The request left the checked host.")
        return await self._inner.handle_async_request(
            httpx.Request(
                request.method,
                url.copy_with(host=pinned.ip),
                headers=request.headers,
                stream=request.stream,
                extensions={**request.extensions, "sni_hostname": pinned.host},
            )
        )

    async def aclose(self) -> None:
        await self._inner.aclose()


class _LimitedStream(httpx.AsyncByteStream):
    def __init__(self, inner: httpx.AsyncByteStream) -> None:
        self._inner = inner

    async def __aiter__(self) -> AsyncIterator[bytes]:
        size = 0
        async for chunk in self._inner:
            size += len(chunk)
            if size > MAX_RESPONSE_BYTES:
                raise ResponseTooLargeError("The reply is larger than 1 MB.")
            yield chunk

    async def aclose(self) -> None:
        await self._inner.aclose()


class _LimitedTransport(httpx.AsyncBaseTransport):
    """Stops reading a reply at the size limit."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._inner.handle_async_request(request)
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            await response.aclose()
            raise ResponseTooLargeError("The reply is compressed, so its size cannot be checked.")
        response.stream = _LimitedStream(response.stream)  # type: ignore[arg-type]
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()


def make_http_client(pinned: PinnedHost | None) -> httpx.AsyncClient:
    """Client that ignores proxy settings and redirects, and stays on the pinned address.

    It asks for uncompressed replies and reads at most MAX_RESPONSE_BYTES of each.
    """
    inner = _PinnedTransport(pinned) if pinned else httpx.AsyncHTTPTransport(trust_env=False)
    return httpx.AsyncClient(
        transport=_LimitedTransport(inner),
        headers={"Accept-Encoding": "identity"},
        follow_redirects=False,
        trust_env=False,
        timeout=60.0,
    )
