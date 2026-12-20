"""Tests for loopback forwarder interface setup inside confined network namespaces."""

from __future__ import annotations

import struct
from unittest.mock import AsyncMock, MagicMock

import pytest

from minime.services import opencode_network_forwarder


@pytest.mark.asyncio
async def test_forwarder_skips_siocsifflags_when_loopback_already_up(monkeypatch) -> None:
    calls: list[int] = []

    def fake_ioctl(_fd, code: int, arg: bytes) -> bytes:
        calls.append(code)
        if code == 0x8913:
            return struct.pack("16sH14x", b"lo", 73)  # IFF_UP | IFF_LOOPBACK | IFF_RUNNING
        raise PermissionError(1, "Operation not permitted")

    fake_sock = MagicMock()
    monkeypatch.setattr(opencode_network_forwarder.socket, "socket", lambda *a, **kw: fake_sock)
    monkeypatch.setattr(opencode_network_forwarder.fcntl, "ioctl", fake_ioctl)

    fake_server = MagicMock()
    fake_server.close = MagicMock()
    fake_server.wait_closed = AsyncMock()
    monkeypatch.setattr(
        opencode_network_forwarder.asyncio, "start_server", AsyncMock(return_value=fake_server)
    )

    fake_proc = MagicMock()
    fake_proc.stdout = AsyncMock()
    fake_proc.stdout.read = AsyncMock(return_value=b"")
    fake_proc.stderr = AsyncMock()
    fake_proc.stderr.read = AsyncMock(return_value=b"")
    fake_proc.wait = AsyncMock(return_value=0)
    monkeypatch.setattr(
        opencode_network_forwarder.asyncio,
        "create_subprocess_exec",
        AsyncMock(return_value=fake_proc),
    )

    rc = await opencode_network_forwarder._run(18080, ["true"])
    assert rc == 0
    assert calls == [0x8913]
    fake_sock.close.assert_called_once()


@pytest.mark.asyncio
async def test_forwarder_sets_iff_up_when_loopback_is_down(monkeypatch) -> None:
    calls: list[tuple[int, int]] = []

    def fake_ioctl(_fd, code: int, arg: bytes) -> bytes:
        flags = struct.unpack("16sH14x", arg)[1]
        calls.append((code, flags))
        if code == 0x8913:
            return struct.pack("16sH14x", b"lo", 8)  # IFF_LOOPBACK without IFF_UP
        return arg

    fake_sock = MagicMock()
    monkeypatch.setattr(opencode_network_forwarder.socket, "socket", lambda *a, **kw: fake_sock)
    monkeypatch.setattr(opencode_network_forwarder.fcntl, "ioctl", fake_ioctl)

    fake_server = MagicMock()
    fake_server.close = MagicMock()
    fake_server.wait_closed = AsyncMock()
    monkeypatch.setattr(
        opencode_network_forwarder.asyncio, "start_server", AsyncMock(return_value=fake_server)
    )

    fake_proc = MagicMock()
    fake_proc.stdout = AsyncMock()
    fake_proc.stdout.read = AsyncMock(return_value=b"")
    fake_proc.stderr = AsyncMock()
    fake_proc.stderr.read = AsyncMock(return_value=b"")
    fake_proc.wait = AsyncMock(return_value=0)
    monkeypatch.setattr(
        opencode_network_forwarder.asyncio,
        "create_subprocess_exec",
        AsyncMock(return_value=fake_proc),
    )

    rc = await opencode_network_forwarder._run(18080, ["true"])
    assert rc == 0
    assert calls == [(0x8913, 0), (0x8914, 9)]
    fake_sock.close.assert_called_once()
