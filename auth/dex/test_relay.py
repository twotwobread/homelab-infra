import asyncio
from ipaddress import IPv4Network
from pathlib import Path
import ssl
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import relay


class RelayTest(unittest.IsolatedAsyncioTestCase):
    def test_destination_is_local_tailscale_ip_on_8443(self):
        with patch.object(relay.subprocess, "check_output", return_value="100.80.1.2\n") as lookup:
            self.assertEqual(relay.serve_endpoint(), ("100.80.1.2", 8443))
            lookup.assert_called_once_with(["tailscale", "ip", "-4"], text=True)
        with patch.object(relay.subprocess, "check_output", return_value="10.42.0.1"):
            with self.assertRaises(ValueError):
                relay.serve_endpoint()

    async def listener(self, handler):
        server = await asyncio.start_server(handler, "127.0.0.1", 0)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        return server.sockets[0].getsockname()

    async def test_rejected_peer_never_dials(self):
        self.assertEqual(relay.LISTEN, ("10.42.0.1", 8443))
        self.assertEqual(relay.PODS, IPv4Network("10.42.0.0/24"))
        dial = asyncio.open_connection
        address = await self.listener(lambda r, w: relay.relay(r, w, ("127.0.0.1", 1)))
        with patch.object(relay.asyncio, "open_connection") as outbound:
            reader, writer = await dial(*address)
            self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")
            outbound.assert_not_called()
            writer.close()
            await writer.wait_closed()

    async def test_tls_passthrough(self):
        hostname = "nika.tail132c0e.ts.net"
        with tempfile.TemporaryDirectory() as tmp:
            key, cert = Path(tmp) / "key", Path(tmp) / "cert"
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                            "-subj", "/CN=relay-test", "-addext", "subjectAltName=DNS:" + hostname,
                            "-days", "1", "-keyout", key, "-out", cert],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(cert, key)
            client = ssl.create_default_context(cafile=str(cert))

        async def echo(reader, writer):
            writer.write(await reader.readexactly(4))
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        async with await asyncio.start_server(echo, "127.0.0.1", 0, ssl=tls) as server:
            upstream = server.sockets[0].getsockname()
            address = await self.listener(lambda r, w: relay.relay(r, w, upstream))
            with patch.object(relay, "PODS", IPv4Network("127.0.0.1/32")):
                async with asyncio.timeout(5):
                    reader, writer = await asyncio.open_connection(*address, ssl=client, server_hostname=hostname)
                    writer.write(b"ping")
                    self.assertEqual(await reader.read(), b"ping")
                    writer.close()
                    await writer.wait_closed()
