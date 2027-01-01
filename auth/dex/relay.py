"""Forward MiniPC pod TCP streams to this host's Tailscale Serve listener."""
import asyncio
from contextlib import closing
from ipaddress import IPv4Address, IPv4Network
import subprocess

LISTEN = ("10.42.0.1", 8443)
PODS = IPv4Network("10.42.0.0/24")


async def copy_stream(reader, writer):
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()
    writer.write_eof()


async def relay(reader, writer, upstream):
    with closing(writer):
        if IPv4Address(writer.get_extra_info("peername")[0]) not in PODS:
            return
        try:
            async with asyncio.timeout(120):
                remote, outbound = await asyncio.open_connection(*upstream)
                with closing(outbound):
                    async with asyncio.TaskGroup() as tasks:
                        tasks.create_task(copy_stream(reader, outbound))
                        tasks.create_task(copy_stream(remote, writer))
        except* OSError:
            # A reset, timeout or unreachable Serve listener ends this connection.
            pass


def serve_endpoint():
    address = IPv4Address(subprocess.check_output(["tailscale", "ip", "-4"], text=True).strip())
    if address not in IPv4Network("100.64.0.0/10"):
        raise ValueError("Expected the local Tailscale IPv4 address")
    return str(address), 8443


async def main():
    upstream = serve_endpoint()
    server = await asyncio.start_server(lambda r, w: relay(r, w, upstream), *LISTEN)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
