"""Loopback HTTP to private Unix-socket relay used inside a network namespace."""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import os
import socket
import struct
import sys


async def _relay(client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter) -> None:
    socket_path = os.environ.get("MINIME_BUDGET_GATEWAY_SOCKET", "")
    if not socket_path:
        raise RuntimeError("budget gateway socket is not configured")
    server_reader, server_writer = await asyncio.open_unix_connection(socket_path)

    async def copy(source: asyncio.StreamReader, target: asyncio.StreamWriter) -> None:
        while block := await source.read(64 * 1024):
            target.write(block)
            await target.drain()
        try:
            target.write_eof()
        except (AttributeError, OSError):
            pass

    tasks = {
        asyncio.create_task(copy(client_reader, server_writer)),
        asyncio.create_task(copy(server_reader, client_writer)),
    }
    try:
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*done, *pending, return_exceptions=True)
    finally:
        server_writer.close()
        client_writer.close()
        await asyncio.gather(server_writer.wait_closed(), client_writer.wait_closed(), return_exceptions=True)


async def _run(port: int, command: list[str]) -> int:
    if not command:
        raise ValueError("confined command is required")
    control = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        request = struct.pack("16sH14x", b"lo", 0)
        flags = struct.unpack("16sH14x", fcntl.ioctl(control, 0x8913, request))[1]
        if not (flags & 1):
            fcntl.ioctl(control, 0x8914, struct.pack("16sH14x", b"lo", flags | 1))
    finally:
        control.close()
    server = await asyncio.start_server(_relay, host="127.0.0.1", port=port)
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    async def forward(reader: asyncio.StreamReader, target) -> None:
        while block := await reader.read(64 * 1024):
            target.write(block)
            target.flush()

    stdout_task = asyncio.create_task(forward(process.stdout, sys.stdout.buffer))
    stderr_task = asyncio.create_task(forward(process.stderr, sys.stderr.buffer))
    try:
        return_code = await process.wait()
        await asyncio.gather(stdout_task, stderr_task)
        return return_code
    finally:
        server.close()
        await server.wait_closed()
        if process.returncode is None:
            process.kill()
            await process.wait()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    return asyncio.run(_run(args.port, command))


if __name__ == "__main__":
    raise SystemExit(main())
