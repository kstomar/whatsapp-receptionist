"""Outbound requests to addresses typed by a user, protected against server-side request forgery."""
import asyncio
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import httpx

from app.config import get_config


class UnsafeUrl(Exception):
    pass


async def resolve_public(url: str) -> tuple[str, str]:
    """Return (host, address), refusing private, loopback, link-local and metadata addresses."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise UnsafeUrl("Only http and https addresses are allowed")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        found = await asyncio.get_running_loop().getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as error:
        raise UnsafeUrl(f"Cannot find {parts.hostname}") from error
    addresses = [info[4][0] for info in found]
    if not get_config().allow_private_urls and not all(ipaddress.ip_address(a).is_global for a in addresses):
        raise UnsafeUrl("This address points to a private network")
    return parts.hostname, addresses[0]


def http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=20, follow_redirects=False)


async def request(method: str, url: str, *, max_bytes: int = 5_000_000, **kwargs) -> tuple[httpx.Response, bytes]:
    headers = {"User-Agent": "Mozilla/5.0 (compatible; ReceptionistBot/1.0)", **kwargs.pop("headers", {})}
    for _ in range(5):
        host, address = await resolve_public(url)
        parts = urlsplit(url)
        # Connect to the address that was checked, so DNS cannot change between check and use.
        literal = f"[{address}]" if ":" in address else address
        pinned = parts._replace(netloc=literal + (f":{parts.port}" if parts.port else "")).geturl()
        async with http_client() as client:
            outgoing = client.build_request(method, pinned, headers={**headers, "Host": parts.netloc.split("@")[-1]},
                                            extensions={"sni_hostname": host}, **kwargs)
            response = await client.send(outgoing, stream=True)
            try:
                if response.is_redirect and method == "GET":
                    url = urljoin(url, response.headers["location"])
                    continue
                body = b""
                async for part in response.aiter_bytes():
                    body += part
                    if len(body) > max_bytes:
                        raise UnsafeUrl("The page is too large")
                return response, body
            finally:
                await response.aclose()
    raise UnsafeUrl("Too many redirects")
