"""Operator entry point. Only the signing request consumes an operator token."""
import getpass
import io
import json
import logging
import os
import re
import resource
import socket
import stat
import sys
import time
import uuid
import warnings
from pathlib import Path
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

import paramiko
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path("/etc/homelab-access")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def post(base, path, body, token, wrap=None):
    headers = {"X-Vault-Token": token, "Content-Type": "application/json"}
    if wrap:
        headers["X-Vault-Wrap-TTL"] = wrap
    request = Request(base + "/v1/" + path, json.dumps(body).encode(), headers)
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=8) as response:
        return {} if response.status == 204 else json.load(response)


def ephemeral_key():
    private = Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH,
        serialization.NoEncryption())
    return paramiko.Ed25519Key.from_private_key(io.StringIO(private.decode()))


def sign(base, token, key, grant, ttl="60s"):
    body = {"public_key": key.get_name() + " " + key.get_base64(),
            "valid_principals": "homelab-ops", "key_id": grant, "ttl": ttl}
    return post(base, "homelab-ssh/sign/status", body, token, "60s")["wrap_info"]["token"]


def connect(host, pinned, key):
    transport = paramiko.Transport(socket.create_connection((host, 2222), timeout=8))
    try:
        transport.start_client(timeout=8)
        if transport.get_remote_server_key() != pinned:
            raise ValueError
        transport.auth_publickey("homelab-ops", key)
        return transport
    except BaseException:
        transport.close()
        raise


def check(host, pinned, key):
    with connect(host, pinned, key) as transport:
        with transport.open_session(timeout=8) as channel:
            channel.settimeout(10)
            channel.invoke_shell()
            # The forced command returns only an exit code. No remote text is logged.
            deadline = time.monotonic() + 10
            while not channel.exit_status_ready():
                if time.monotonic() > deadline:
                    raise TimeoutError
                time.sleep(.05)
            return channel.recv_exit_status()


def main(args):
    if len(args) != 2 or args[0] not in {"package", "database"}:
        raise ValueError
    action, identifier = args
    parsed = uuid.UUID(identifier)
    if parsed.version != 4 or str(parsed) != identifier:
        raise ValueError
    site = json.loads((ROOT / "site.json").read_text())
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]+)?", site["vault"]):
        raise ValueError
    pinned = paramiko.HostKeys(str(ROOT / "known_hosts")).lookup(
        f'[{site["host"]}]:2222')["ssh-ed25519"]
    warnings.simplefilter("error", getpass.GetPassWarning)
    if sys.stdin.isatty():
        token = getpass.getpass(f"Approve {action} on {site['host']} for {identifier} (Vault token): ")
    elif stat.S_ISFIFO(os.fstat(0).st_mode):
        token = sys.stdin.buffer.readline(4096).decode().strip()
    else:
        raise ValueError
    key = ephemeral_key()
    grant = f"{identifier}:{action}:{int(time.time()) + 60}"
    wrapped = sign(site["vault"], token, key, grant)
    cert = post(site["vault"], "sys/wrapping/unwrap", {}, wrapped)["data"]["signed_key"]
    key.load_certificate(cert)
    return check(site["host"], pinned, key)


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.environ.pop("SSLKEYLOGFILE", None)
    logging.disable(logging.CRITICAL)
    try:
        code = main(sys.argv[1:])
    except Exception:
        code = 1
    print({0: "Status confirmed.", 2: "Status check failed."}.get(code, "Request refused."))
    sys.exit(code if code in (0, 2) else 1)
