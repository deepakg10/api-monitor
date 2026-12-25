import asyncio
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import trustme

from app import checker
from app.checker import run_check
from app.netguard import BlockedTarget, is_public, resolve


class Handler(BaseHTTPRequestHandler):
    seen_hosts: list[str] = []

    def do_GET(self):
        self.seen_hosts.append(self.headers["Host"])
        if self.path == "/slow":
            time.sleep(1.5)
        status = int(self.path[1:]) if self.path[1:].isdigit() else 200
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "/500")
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_HEAD = do_GET

    def log_message(self, *args):
        pass


def start(tls_context=None):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    if tls_context:
        server.socket = tls_context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture(scope="module")
def web():
    server = start()
    yield f"http://localhost:{server.server_port}"
    server.shutdown()


@pytest.fixture(scope="module")
def ca():
    return trustme.CA()


@pytest.fixture(scope="module")
def secure_port(ca):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ca.issue_cert("shop.example").configure_cert(context)
    server = start(context)
    yield server.server_port
    server.shutdown()


def check(url, **options):
    return asyncio.run(run_check(url, allow_private=True, **options))


def test_healthy_service(web):
    result = check(web + "/200")
    assert (result.ok, result.status_code, result.error) == (True, 200, None)
    assert result.latency_ms > 0
    assert Handler.seen_hosts[-1] == web.removeprefix("http://")


def test_server_error(web):
    result = check(web + "/503", method="HEAD")
    assert (result.ok, result.status_code) == (False, 503)
    assert result.error == "Unexpected status 503"


def test_expected_status(web):
    assert check(web + "/401", expected_status=401).ok
    assert not check(web + "/200", expected_status=204).ok


def test_redirects_are_not_followed(web):
    assert check(web + "/302").status_code == 302


def test_timeout(web):
    result = check(web + "/slow", timeout_seconds=0.3)
    assert result.error == "No answer within 0.3 seconds"


def test_nothing_listening():
    assert check("http://127.0.0.1:9/").error == "Could not connect"


def point_to_localhost(monkeypatch):
    async def local(*args):
        return ["127.0.0.1"]

    monkeypatch.setattr(checker, "resolve", local)


def test_second_address_is_tried_when_the_first_does_not_answer(monkeypatch, web):
    async def both(*args):
        return ["127.0.0.2", "127.0.0.1"]

    monkeypatch.setattr(checker, "resolve", both)
    assert check(web + "/200").ok
    assert check(web + "/503").status_code == 503


def test_one_address_of_each_kind_is_used(monkeypatch):
    async def main():
        async def several(*args, **kwargs):
            found = ["2606:4700::1", "2606:4700::2", "8.8.8.8", "8.8.4.4"]
            return [(0, 0, 0, "", (address, 80)) for address in found]

        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", several)
        assert await resolve("both.example", 80, False) == ["2606:4700::1", "8.8.8.8"]

    asyncio.run(main())


def trusting(ca):
    context = ssl.create_default_context()
    ca.configure_trust(context)
    return context


def test_tls_uses_the_host_name_not_the_address(monkeypatch, ca, secure_port):
    point_to_localhost(monkeypatch)
    assert check(f"https://shop.example:{secure_port}/", tls=trusting(ca)).ok


def test_tls_certificate_for_another_name_is_refused(monkeypatch, ca, secure_port):
    point_to_localhost(monkeypatch)
    result = check(f"https://other.example:{secure_port}/", tls=trusting(ca))
    assert result.error == "The TLS certificate is not valid"


def test_untrusted_certificate_is_refused(monkeypatch, secure_port):
    point_to_localhost(monkeypatch)
    result = check(f"https://shop.example:{secure_port}/")
    assert result.error == "The TLS certificate is not valid"


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254", "0.0.0.0",
        "100.64.0.1", "224.0.0.1", "::1", "fe80::1%eth0", "fd00::1", "::ffff:127.0.0.1",
        "64:ff9b::a9fe:a9fe", "2002:7f00:1::",
    ],
)  # fmt: skip
def test_internal_addresses_are_not_public(address):
    assert not is_public(address)


@pytest.mark.parametrize("address", ["8.8.8.8", "2606:4700:4700::1111", "::ffff:8.8.8.8"])
def test_public_addresses(address):
    assert is_public(address)


@pytest.mark.parametrize(
    "url",
    ["http://localhost/", "http://127.1/", "http://2130706433/", "http://[::1]/", "http://0/"],
)
def test_internal_targets_are_blocked_however_they_are_written(url):
    result = asyncio.run(run_check(url, timeout_seconds=5))
    assert not result.ok
    assert result.status_code is None
    assert "not allowed" in result.error or "could not be found" in result.error


def test_one_internal_address_is_enough_to_block(monkeypatch):
    async def main():
        async def mixed(*args, **kwargs):
            return [(0, 0, 0, "", ("8.8.8.8", 80)), (0, 0, 0, "", ("10.0.0.1", 80))]

        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", mixed)
        with pytest.raises(BlockedTarget):
            await resolve("mixed.example", 80, False)

    asyncio.run(main())
