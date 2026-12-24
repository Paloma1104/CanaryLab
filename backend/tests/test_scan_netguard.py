"""Step S2.2: the SSRF guard for outbound requests from the hosted service."""

from __future__ import annotations

import gzip
import socket

import httpx
import pytest
import respx

from app.scan.netguard import (
    MAX_RESPONSE_BYTES,
    BlockedAddressError,
    PinnedHost,
    ResponseTooLargeError,
    check_url,
    make_http_client,
)

PUBLIC_IP = "93.184.215.14"


def _dns(*ips: str):
    def resolve(host, port, *args, **kwargs):
        return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, 1, 6, "", (ip, port))
                for ip in ips]

    return resolve


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1", "0.0.0.0", "10.1.2.3", "172.16.0.1", "192.168.1.1",  # loopback, RFC 1918
        "169.254.169.254", "169.254.1.1",  # cloud metadata and link-local
        "100.64.0.1", "100.100.100.200",  # CGNAT, including Alibaba's metadata address
        "168.63.129.16",  # Azure's platform address, which is in a public range
        "224.0.0.1", "240.0.0.1", "255.255.255.255", "192.0.2.1", "198.18.0.1",
        "::1", "::", "fe80::1", "fc00::1", "fd00:ec2::254", "ff02::1", "2001:db8::1",
        "::ffff:127.0.0.1", "::ffff:10.0.0.1",  # IPv4-mapped
        "::127.0.0.1",  # IPv4-compatible
        "64:ff9b::a9fe:a9fe", "2002:7f00:1::", "2001:0:7f00:1::",  # NAT64, 6to4, Teredo
    ],
)
def test_non_public_addresses_are_refused(ip: str) -> None:
    with pytest.raises(BlockedAddressError) as err:
        check_url("https://model.example.com/v1", resolve=_dns(ip))
    assert ip not in str(err.value)  # do not reveal what an internal name resolves to


def test_one_private_answer_among_public_ones_is_refused() -> None:
    with pytest.raises(BlockedAddressError):
        check_url("https://model.example.com/v1", resolve=_dns(PUBLIC_IP, "10.0.0.5"))


@pytest.mark.parametrize("host", ["127.0.0.1", "[::1]", "169.254.169.254", "localhost"])
def test_literal_and_local_hosts_are_refused_with_real_resolution(host: str) -> None:
    with pytest.raises(BlockedAddressError):
        check_url(f"https://{host}/v1")


@pytest.mark.parametrize(
    "url",
    [
        "http://model.example.com/v1", "ftp://model.example.com", "file:///etc/passwd",
        "https://model.example.com:22/v1", "https://model.example.com:8443/v1",
        "https://user:pw@model.example.com/v1", "https:///v1", "not a url", "https://[bad/v1",
    ],
)
def test_other_schemes_ports_and_malformed_urls_are_refused(url: str) -> None:
    with pytest.raises(BlockedAddressError) as err:
        check_url(url, resolve=_dns(PUBLIC_IP))
    assert "pw" not in str(err.value)


def test_unresolvable_host_is_refused() -> None:
    def fail(*args, **kwargs):
        raise socket.gaierror("no such host")

    with pytest.raises(BlockedAddressError, match="could not be resolved"):
        check_url("https://model.example.com/v1", resolve=fail)


@pytest.mark.parametrize(("url", "port"), [("https://m.example.com/v1", 443),
                                           ("https://m.example.com:80/v1", 80)])
def test_public_host_is_accepted_and_pinned(url: str, port: int) -> None:
    pinned = check_url(url, resolve=_dns(PUBLIC_IP))
    assert pinned == PinnedHost(host="m.example.com", port=port, ip=PUBLIC_IP)


PINNED = PinnedHost(host="m.example.com", port=443, ip=PUBLIC_IP)


@respx.mock
async def test_requests_go_to_the_pinned_address_with_the_original_host_name() -> None:
    route = respx.get(f"https://{PUBLIC_IP}/v1/x").respond(200, text="ok")
    async with make_http_client(PINNED) as client:
        assert (await client.get("https://m.example.com/v1/x")).text == "ok"
    request = route.calls.last.request
    assert request.headers["host"] == "m.example.com"
    assert request.extensions["sni_hostname"] == "m.example.com"  # the certificate is checked


@respx.mock
async def test_redirects_are_not_followed() -> None:
    respx.get(f"https://{PUBLIC_IP}/v1/x").respond(
        302, headers={"location": "http://169.254.169.254/latest/meta-data"}
    )
    async with make_http_client(PINNED) as client:
        assert (await client.get("https://m.example.com/v1/x")).status_code == 302
        # Even a caller that asks for redirects cannot leave the pinned host.
        with pytest.raises(BlockedAddressError):
            await client.get("https://m.example.com/v1/x", follow_redirects=True)
    assert len(respx.calls) == 2


@pytest.mark.parametrize("url", ["https://other.example.com/", "http://m.example.com/",
                                 "https://m.example.com:80/"])
async def test_client_refuses_any_other_origin(url: str) -> None:
    async with make_http_client(PINNED) as client:
        with pytest.raises(BlockedAddressError):
            await client.get(url)


async def test_client_ignores_proxy_settings(monkeypatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    client = make_http_client(None)  # the CLI skips the guard
    assert isinstance(client, httpx.AsyncClient)
    assert client.follow_redirects is False
    assert client.trust_env is False
    await client.aclose()


class _Endless(httpx.AsyncByteStream):
    """A body with no Content-Length that would never stop."""

    def __init__(self) -> None:
        self.sent = 0

    async def __aiter__(self):
        while True:
            self.sent += 100_000
            yield b"x" * 100_000


@pytest.mark.parametrize("pinned", [PINNED, None])
@respx.mock
async def test_a_reply_over_the_limit_is_cut_off(pinned: PinnedHost | None) -> None:
    body = _Endless()
    respx.route().mock(return_value=httpx.Response(200, stream=body))
    async with make_http_client(pinned) as client:
        with pytest.raises(ResponseTooLargeError):
            await client.post("https://m.example.com/", json={})
    assert body.sent <= MAX_RESPONSE_BYTES + 100_000


@respx.mock
async def test_a_reply_at_the_limit_is_read() -> None:
    respx.route().mock(return_value=httpx.Response(200, content=b"x" * MAX_RESPONSE_BYTES))
    async with make_http_client(None) as client:
        assert len((await client.get("https://m.example.com/")).content) == MAX_RESPONSE_BYTES


@respx.mock
async def test_compressed_replies_are_not_unpacked() -> None:
    packed = gzip.compress(b"x" * 10 * MAX_RESPONSE_BYTES)
    route = respx.route().mock(
        return_value=httpx.Response(200, stream=httpx.ByteStream(packed),
                                    headers={"Content-Encoding": "gzip"})
    )
    async with make_http_client(None) as client:
        with pytest.raises(ResponseTooLargeError):
            await client.get("https://m.example.com/")
    assert route.calls.last.request.headers["accept-encoding"] == "identity"
