"""Regression test for forwarding streaming request bodies.

A file-like or iterator request body must be forwarded to the real server with a
``Content-Length`` rather than chunk-encoded. ``http.client`` chunk-encodes a
file-like body when no length is known, and chunked request bodies are rejected
by some servers (including the wsgiref-based test server), which then close the
connection mid-send and surface as ``BrokenPipeError``.

A caller that sets ``Transfer-Encoding: chunked`` itself and passes
``encode_chunked=True``, as urllib.request does, still gets its body chunk-encoded.
"""

import http.client as httplib
import socket
import threading
from contextlib import suppress
from io import BytesIO
from urllib.request import Request, urlopen

import pytest

import vcr


def _capturing_server():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(5)
    port = sock.getsockname()[1]
    captured = {}

    def serve():
        while True:
            try:
                conn, _ = sock.accept()
            except OSError:
                return
            try:
                buf = b""
                while b"\r\n\r\n" not in buf:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                headers, _, body = buf.partition(b"\r\n\r\n")
                if b"transfer-encoding: chunked" in headers.lower():
                    # Read up to the last chunk, or what arrives before the client stops sending.
                    conn.settimeout(1)
                    with suppress(TimeoutError):
                        while not body.endswith(b"0\r\n\r\n"):
                            chunk = conn.recv(4096)
                            if not chunk:
                                break
                            body += chunk
                captured.setdefault("headers", headers.decode())
                captured.setdefault("body", body)
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
                conn.close()
            except OSError:
                pass

    threading.Thread(target=serve, daemon=True).start()
    return sock, port, captured


@pytest.mark.parametrize(
    "body",
    [BytesIO(b"1234567890"), iter([b"12345", b"67890"])],
    ids=["file", "iterator"],
)
def test_streaming_body_forwarded_with_content_length(tmpdir, body):
    server_sock, port, captured = _capturing_server()
    try:
        with vcr.use_cassette(str(tmpdir.join("stream.yml"))):
            conn = httplib.HTTPConnection("127.0.0.1", port)
            conn.request("POST", "/", body=body)
            conn.getresponse()
    finally:
        server_sock.close()

    headers = captured["headers"].lower()
    assert "content-length: 10" in headers
    assert "transfer-encoding: chunked" not in headers


@pytest.mark.parametrize(
    "body",
    [BytesIO(b"1234567890"), iter([b"12345", b"67890"])],
    ids=["file", "iterator"],
)
def test_urllib_streaming_body_forwarded_chunk_encoded(tmpdir, body):
    # urllib.request sends a body of unknown length with a Transfer-Encoding: chunked
    # header and encode_chunked=True, which tells http.client to encode it.
    server_sock, port, captured = _capturing_server()
    try:
        with vcr.use_cassette(str(tmpdir.join("stream.yml"))):
            urlopen(Request(f"http://127.0.0.1:{port}/", data=body))
    finally:
        server_sock.close()

    assert "transfer-encoding: chunked" in captured["headers"].lower()
    assert captured["body"] == b"A\r\n1234567890\r\n0\r\n\r\n"
