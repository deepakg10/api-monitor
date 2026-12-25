"""Stops monitors from being pointed at internal services (SSRF protection)."""

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

_NAT64 = ipaddress.ip_network("64:ff9b::/96")


class BlockedTarget(ValueError):
    """The address is not allowed. The message is safe to show to the user."""


def check_url(url: str) -> str:
    """Checks the shape of a URL and returns it unchanged."""
    try:
        parts = urlsplit(url)
        host, _ = parts.hostname, parts.port
    except ValueError:
        raise BlockedTarget("This is not a valid web address.") from None
    if parts.scheme not in ("http", "https") or not host:
        raise BlockedTarget("Use a full address that starts with http:// or https://.")
    if parts.username is not None or parts.password is not None:
        raise BlockedTarget("Remove the user name and password from the address.")
    if any(c.isspace() or not c.isprintable() for c in url) or "\\" in url:
        raise BlockedTarget("The address contains characters that are not allowed.")
    return url


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address):
        # These forms hide an IPv4 address inside an IPv6 one.
        inner = ip.ipv4_mapped or ip.sixtofour
        if inner is None and ip in _NAT64:
            inner = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if inner is not None:
            return is_public(str(inner))
    return ip.is_global and not ip.is_multicast


async def resolve(host: str, port: int, allow_private: bool) -> list[str]:
    """Returns the exact addresses to try: the first one of each kind (IPv6 and IPv4).

    The caller must connect to these addresses and not look the name up again. Otherwise a
    hostile DNS server could answer with a public address here and an internal one later.
    """
    loop = asyncio.get_running_loop()
    try:
        found = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise BlockedTarget("The host name could not be found.") from None
    addresses = [str(item[4][0]) for item in found]
    if not allow_private and not all(is_public(a) for a in addresses):
        raise BlockedTarget("Private and internal addresses are not allowed.")
    by_kind: dict[bool, str] = {}
    for address in addresses:
        by_kind.setdefault(":" in address, address)
    return list(by_kind.values())
