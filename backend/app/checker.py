"""Runs one HTTP check."""

import asyncio
import ssl
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from .netguard import BlockedTarget, check_url, resolve


@dataclass(frozen=True, slots=True)
class Result:
    ok: bool
    status_code: int | None = None
    latency_ms: float | None = None
    error: str | None = None


async def run_check(
    url: str,
    method: str = "GET",
    expected_status: int | None = None,
    timeout_seconds: float = 10,
    allow_private: bool = False,
    tls: ssl.SSLContext | None = None,
) -> Result:
    try:
        async with asyncio.timeout(timeout_seconds):
            parts = urlsplit(check_url(url))
            host = parts.hostname or ""
            port = parts.port or (443 if parts.scheme == "https" else 80)
            addresses = await resolve(host, port, allow_private)
            async with httpx.AsyncClient(
                verify=tls or True, trust_env=False, follow_redirects=False, timeout=timeout_seconds
            ) as client:
                for i, address in enumerate(addresses):
                    last = i == len(addresses) - 1
                    # Leave time for the second address if the first one never answers.
                    connect = timeout_seconds if last else timeout_seconds / 2
                    start = time.perf_counter()
                    try:
                        # Connect to the checked address, but keep the real name for the Host
                        # header and for the TLS certificate check.
                        async with client.stream(
                            method,
                            httpx.URL(url).copy_with(host=address),
                            headers={
                                "Host": httpx.URL(url).netloc.decode(),
                                "User-Agent": "api-monitor/1",
                            },
                            extensions={"sni_hostname": host},
                            timeout=httpx.Timeout(timeout_seconds, connect=connect),
                        ) as response:
                            # The body is not read, so a huge response cannot use up memory.
                            latency = round((time.perf_counter() - start) * 1000, 1)
                            status = response.status_code
                        break
                    except (httpx.ConnectError, httpx.ConnectTimeout):
                        if last:
                            raise
    except (TimeoutError, httpx.TimeoutException):
        return Result(False, error=f"No answer within {timeout_seconds:g} seconds")
    except BlockedTarget as problem:
        return Result(False, error=str(problem))
    except httpx.ConnectError as problem:
        if "certificate" in str(problem).lower():
            return Result(False, error="The TLS certificate is not valid")
        return Result(False, error="Could not connect")
    except (httpx.HTTPError, httpx.InvalidURL, OSError):
        return Result(False, error="The connection failed")

    ok = status == expected_status if expected_status else 200 <= status < 400
    return Result(ok, status, latency, None if ok else f"Unexpected status {status}")
