"""Normalize proxy metadata using the immediate socket peer."""

import re
from ipaddress import IPv4Network, IPv6Network, ip_address, ip_network

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

ProxyNetworks = tuple[IPv4Network | IPv6Network, ...]
_FORWARDED_HOST = re.compile(r"(?:[a-zA-Z0-9.-]+|\[[0-9a-fA-F:.]+\])(?::[0-9]{1,5})?")


def parse_trusted_proxies(raw: str) -> ProxyNetworks:
    if not raw.strip():
        return ()
    try:
        networks = tuple(ip_network(value.strip()) for value in raw.split(","))
    except ValueError as exc:
        raise ValueError("CPEDGE_TRUSTED_PROXY_CIDRS requires IP addresses or CIDRs") from exc
    if any(network.prefixlen == 0 for network in networks):
        raise ValueError("CPEDGE_TRUSTED_PROXY_CIDRS cannot trust every address")
    return networks


def _single_header(headers: Headers, name: str) -> str:
    values = headers.getlist(name)
    return values[0].strip() if len(values) == 1 else ""


class TrustedProxyMiddleware:
    def __init__(self, app: ASGIApp, trusted_proxies: ProxyNetworks) -> None:
        self.app = app
        self.trusted_proxies = trusted_proxies

    def _is_trusted_peer(self, host: str) -> bool:
        try:
            peer = ip_address(host)
        except ValueError:
            return False
        return any(peer in network for network in self.trusted_proxies)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return

        incoming = Headers(scope=scope)
        headers = [
            (name, value) for name, value in incoming.raw
            if name.lower() not in {b"forwarded", b"x-real-ip"}
            and not name.lower().startswith(b"x-forwarded-")
        ]
        # Keep the scope shared with outer middleware that reads router metadata after dispatch.
        scope["headers"] = headers
        if scope.get("client") and self._is_trusted_peer(scope["client"][0]):
            self._apply_forwarding(scope, incoming, headers)
        await self.app(scope, receive, send)

    def _apply_forwarding(self, scope: Scope, incoming: Headers, headers: list[tuple[bytes, bytes]]) -> None:
        address = _single_header(incoming, "x-forwarded-for")
        if address and "%" not in address:
            try:
                scope["client"] = (str(ip_address(address)), 0)
            except ValueError:
                pass
        scheme = _single_header(incoming, "x-forwarded-proto")
        if scheme in {"http", "https"}:
            scope["scheme"] = {"http": "ws", "https": "wss"}[scheme] if scope["type"] == "websocket" else scheme
        host = _single_header(incoming, "x-forwarded-host")
        if _FORWARDED_HOST.fullmatch(host):
            headers.append((b"x-forwarded-host", host.encode("ascii")))
