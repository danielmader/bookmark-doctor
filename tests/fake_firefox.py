"""A stand-in for Firefox's Marionette server, in-process or as a process started like Firefox.

It speaks Marionette's framing: a hello, then [0, id, name, params] → [1, id, error, result].
As a process it reads the port from the profile's user.js, the way Firefox does. Flags before
--profile make it misbehave: --silent never says hello, --stubborn ignores Quit and SIGTERM.
"""

import asyncio
import json
import re
import signal
import sys
from collections.abc import Collection
from pathlib import Path


def server(
    pages: dict[str, dict], slow: Collection[str] = (), stuck: Collection[str] = (), dies_on: Collection[str] = (),
    on_quit=None, silent: bool = False, stubborn: bool = False,
):
    """A connection handler. slow: navigation times out but the page shows; stuck: it never leaves
    the previous page; dies_on: Firefox goes away; silent: no hello; stubborn: Quit is ignored."""
    current = {"url": "about:blank"}

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        def send(obj) -> None:
            data = json.dumps(obj).encode()
            writer.write(str(len(data)).encode() + b":" + data)

        if silent:
            await asyncio.Event().wait()
        send({"applicationType": "gecko", "marionetteProtocol": 3})
        while True:
            try:
                size = int((await reader.readuntil(b":"))[:-1])
            except (asyncio.IncompleteReadError, ConnectionResetError):
                return
            _, msg_id, name, params = json.loads(await reader.readexactly(size))
            if name == "WebDriver:Navigate":
                url = params["url"]
                if url in dies_on:
                    writer.close()
                    return
                if url not in stuck:
                    current["url"] = url
                late = url in slow or url in stuck
                send([1, msg_id, {"error": "timeout", "message": "slow"} if late else None, None])
            elif name == "WebDriver:ExecuteScript":
                blank = {"title": "", "final": current["url"], "text": "", "uri": current["url"]}
                send([1, msg_id, None, {"value": pages.get(current["url"], blank)}])
            elif name == "Marionette:Quit" and stubborn:
                continue
            elif name == "Marionette:Quit":
                send([1, msg_id, None, {"cause": "shutdown"}])
                await writer.drain()
                writer.close()
                if on_quit:
                    on_quit()
                return
            else:
                send([1, msg_id, None, {}])
            await writer.drain()

    return handle


async def _main(profile: Path, flags: list[str]) -> None:
    stubborn = "--stubborn" in flags
    if stubborn:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    found = re.search(r'"marionette\.port", (\d+)', (profile / "user.js").read_text())
    assert found is not None
    port = int(found[1])
    page = {"title": "Example Domain", "final": "https://example.com/", "text": "Example text.", "uri": "x"}
    done = asyncio.Event()
    handler = server({"https://example.com/": page}, on_quit=done.set, silent="--silent" in flags, stubborn=stubborn)
    srv = await asyncio.start_server(handler, "127.0.0.1", port)
    async with srv:
        await done.wait()


if __name__ == "__main__":
    at = sys.argv.index("--profile")
    asyncio.run(_main(Path(sys.argv[at + 1]), sys.argv[1:at]))
