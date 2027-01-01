"""Executor: publish a one-use public key and accept a wrapped approval."""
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


def attach(cert, key, identifier, action):
    identity = serialization.load_ssh_public_identity(cert.encode("ascii"))
    if not isinstance(identity, serialization.SSHCertificate):
        raise ValueError
    bound_id, bound_action, deadline = identity.key_id.decode("ascii").split(":")
    public = identity.public_key().public_bytes(
        serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()
    if (identity.valid_principals != [account(action).encode()] or bound_id != identifier or bound_action != action
            or public != key.get_name() + " " + key.get_base64()
            or not time.time() < int(deadline) <= time.time() + 90):
        raise ValueError
    key.load_certificate(cert)


def account(action):
    return "homelab-install" if action == "install-pg16" else "homelab-ops"


def connect(host, pinned, key, user="homelab-ops", port=2222):
    transport = paramiko.Transport(socket.create_connection((host, port), timeout=8))
    try:
        transport.get_security_options().key_types = ("ssh-ed25519",)
        transport.start_client(timeout=8)
        if transport.get_remote_server_key() != pinned:
            raise ValueError
        transport.auth_publickey(user, key)
        return transport
    except BaseException:
        transport.close()
        raise


def check(host, pinned, key, identifier, action):
    with connect(host, pinned, key, account(action)) as transport:
        with transport.open_session(timeout=8) as channel:
            channel.settimeout(10)
            channel.exec_command(f"{identifier}:{action}")
            # The forced command returns only an exit code. No remote text is logged.
            deadline = time.monotonic() + (180 if action == "install-pg16" else 10)
            while not channel.exit_status_ready():
                if time.monotonic() > deadline:
                    raise TimeoutError
                time.sleep(.05)
            return channel.recv_exit_status()


def request_scope(args):
    if len(args) != 2 or args[0] not in {"package", "database", "install-pg16"}:
        raise ValueError
    action, identifier = args
    parsed = uuid.UUID(identifier)
    if parsed.version != 4 or str(parsed) != identifier:
        raise ValueError
    return action, identifier


def site_config():
    site = json.loads((ROOT / "site.json").read_text())
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]+)?", site["vault"]):
        raise ValueError
    return site


def secret(prompt):
    warnings.simplefilter("error", getpass.GetPassWarning)
    if sys.stdin.isatty():
        return getpass.getpass(prompt)
    if stat.S_ISFIFO(os.fstat(0).st_mode):
        return sys.stdin.buffer.readline(4096).decode().strip()
    raise ValueError


def main(args):
    probe = args[:1] == ["--check-primary"]
    action, identifier = request_scope(args[1:] if probe else args)
    site = site_config()
    pinned = paramiko.HostKeys(str(ROOT / "known_hosts")).lookup(
        f'[{site["host"]}]:2222')["ssh-ed25519"]
    if action == "install-pg16" and site["host"] != "localhost":
        raise ValueError
    key = ephemeral_key()
    print(action, identifier, key.get_name(), key.get_base64(), flush=True)
    wrapped = secret("Wrapped approval: ")
    cert = post(site["vault"], "sys/wrapping/unwrap", {}, wrapped)["data"]["signed_key"]
    attach(cert, key, identifier, action)
    if probe:
        pair = Path("/etc/ssh/ssh_host_ed25519_key.pub").read_text().split()[:2]
        primary = paramiko.hostkeys.HostKeyEntry.from_line("localhost " + " ".join(pair)).key
        try:
            with connect("127.0.0.1", primary, key, port=22):
                raise ValueError("primary listener accepted dedicated certificate")
        except paramiko.AuthenticationException:
            pass
    return check(site["host"], pinned, key, identifier, action)


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.environ.pop("SSLKEYLOGFILE", None)
    logging.disable(logging.CRITICAL)
    try:
        code = main(sys.argv[1:])
    except Exception:
        code = 1
    messages = {0: "Status confirmed.", 2: "Status check failed."}
    if sys.argv[1:2] == ["install-pg16"]:
        messages = {0: "Package installed.", 2: "Install refused or failed."}
    print(messages.get(code, "Request refused."))
    sys.exit(code if code in (0, 2) else 1)
