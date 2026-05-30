"""Test fixtures: a fake Helty TCP server."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest

# Canonical replies captured from a real Helty FlowPlus.
DEFAULT_REPLIES: dict[bytes, bytes] = {
    b"VMNM?": b"VMNM VMC_soggiorn",
    b"VMGI?": b"VMGI,00281,00312,00422,00000,16384,04516,00265,00099,04354,00124,00000,00265,00422,00001,00001",  # noqa: E501
    b"VMGH?": b"VMGO,00001,00010,00015,00000,00000,00100,00000,01200,00200,00220,09000,00600,00000,00001,00000",  # noqa: E501
    # Any VMWH... write command is acknowledged with OK.
}


class FakeHelty:
    """A minimal TCP server emulating one command per connection."""

    def __init__(self) -> None:
        self.replies: dict[bytes, bytes] = dict(DEFAULT_REPLIES)
        self.received: list[bytes] = []
        #: Number of leading connections that should reply with an empty payload
        #: (emulating the real unit's intermittent "busy" behaviour).
        self.empty_replies = 0
        self._server: asyncio.AbstractServer | None = None
        self.host = "127.0.0.1"
        self.port = 0

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        command = (await reader.read(64)).strip()
        self.received.append(command)
        if self.empty_replies > 0:
            self.empty_replies -= 1
            writer.close()
            return
        if command in self.replies:
            reply = self.replies[command]
        elif command.startswith(b"VMWH"):
            reply = b"OK"
        else:
            reply = b""
        writer.write(reply)
        await writer.drain()
        writer.close()

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, self.host, 0)
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()


@pytest.fixture
async def fake_helty() -> AsyncIterator[FakeHelty]:
    server = FakeHelty()
    await server.start()
    try:
        yield server
    finally:
        await server.stop()
