"""Makes Ollama on this PC reachable at the API container's own address, 127.0.0.1:11434.

The app only talks to an AI model on its own computer. In Docker that would be the container itself, so
this relay passes bytes from there to the ai-bridge container, which leads to Ollama and nowhere else.
Usage: relay.py <host> <port>
"""

import asyncio
import contextlib
import sys

LISTEN = ("127.0.0.1", 11434)
CHUNK_BYTES = 64 * 1024


async def _copy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    while data := await reader.read(CHUNK_BYTES):
        writer.write(data)
        await writer.drain()
    if writer.can_write_eof():
        writer.write_eof()


async def _serve(target: tuple[str, int], reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """One connection. Any network failure just closes it, and the app reports that the AI is not running."""
    outgoing = None
    try:
        incoming, outgoing = await asyncio.open_connection(*target)
        async with asyncio.TaskGroup() as group:
            group.create_task(_copy(reader, outgoing))
            group.create_task(_copy(incoming, writer))
    except* OSError:
        pass
    finally:
        for stream in filter(None, (writer, outgoing)):
            stream.close()
            with contextlib.suppress(OSError):
                await stream.wait_closed()


async def main(host: str, port: int) -> None:
    server = await asyncio.start_server(lambda r, w: _serve((host, port), r, w), *LISTEN)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], int(sys.argv[2])))
