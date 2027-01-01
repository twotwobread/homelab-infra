"""Run only inside the isolated fixture."""
import concurrent.futures
import json
import logging
import os
import secrets
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib.error import HTTPError

import paramiko
import run

BASE = "https://localhost:8200"
ROOT = secrets.token_hex(32)
os.environ["SSL_CERT_FILE"] = "/run/tls/vault-ca.pem"
logging.disable(logging.CRITICAL)


def admin(path, body):
    return run.post(BASE, path, body, ROOT)


def token(ttl="60s"):
    return admin("auth/token/create", {"policies": ["approve"], "no_default_policy": True,
                                       "num_uses": 1, "ttl": ttl})["auth"]["client_token"]


def denied(func, *args):
    try:
        func(*args)
    except (HTTPError, ValueError, paramiko.SSHException):
        return
    raise AssertionError(func.__name__)


def issue(action="package", ttl="60s"):
    key = run.ephemeral_key()
    grant = f"{uuid.uuid4()}:{action}:{int(time.time()) + 60}"
    single = token()
    wrapped = run.sign(BASE, single, key, grant, ttl)
    denied(run.sign, BASE, single, key, grant)
    cert = run.post(BASE, "sys/wrapping/unwrap", {}, wrapped)["data"]["signed_key"]
    denied(run.post, BASE, "sys/wrapping/unwrap", {}, wrapped)
    key.load_certificate(cert)
    return key


def cli(action, identifier, credential, expected):
    result = subprocess.run([sys.executable, "-I", "run.py", action, identifier],
                            input=credential + "\n", text=True, capture_output=True, timeout=15)
    assert result.returncode == expected and not result.stderr
    assert result.stdout == ("Status confirmed.\n" if expected == 0 else "Request refused.\n")


def tests():
    # The signer is limited to one wrapped signing request. Check the Vault policy directly.
    for _ in range(150):
        if Path(os.environ["SSL_CERT_FILE"]).exists():
            try:
                admin("sys/mounts/homelab-ssh", {"type": "ssh"})
                break
            except OSError:
                pass
        time.sleep(.1)
    else:
        raise RuntimeError("Vault startup")
    ca = admin("homelab-ssh/config/ca", {"generate_signing_key": True})["data"]["public_key"]
    Path("/etc/ssh/homelab-access-ca.pub").write_text(ca)
    admin("homelab-ssh/roles/status", json.loads(Path("role.json").read_text()))
    admin("sys/policies/acl/approve", {"policy": Path("approve.hcl").read_text()})
    subprocess.run(["/usr/sbin/sshd", "-f", "/fixture/sshd.conf"], check=True)
    pinned = paramiko.HostKeys("/etc/homelab-access/known_hosts")["[localhost]:2222"]["ssh-ed25519"]
    denied(run.post, BASE, "auth/token/create", {}, token())
    denied(run.post, BASE, "homelab-ssh/sign/status", {}, token())
    identifier = str(uuid.uuid4())
    cli("package", identifier, token(), 0)
    cli("database", identifier, token(), 1)
    cli("database", str(uuid.uuid4()), token(), 0)
    cli("package", str(uuid.uuid4()), "invalid-fixture-value", 1)
    print("Fixed PG16 package and database checks, invalid token and duplicate ID passed.", flush=True)

    expired = token("1s")
    short_key = issue(ttl="1s")
    time.sleep(2)
    cli("package", str(uuid.uuid4()), expired, 1)
    denied(run.connect, "localhost", pinned, short_key)
    key = issue()
    denied(run.connect, "localhost", run.ephemeral_key(), key)
    denied(run.connect, "localhost", pinned, run.ephemeral_key())
    denied(run.connect, "localhost", pinned, issue("other"))
    with run.connect("localhost", pinned, key) as transport:
        with transport.open_session() as channel:
            denied(channel.get_pty)
        with transport.open_session() as channel:
            channel.exec_command("unapproved argument")
            assert channel.recv_exit_status() == 1
        denied(transport.open_channel, "direct-tcpip", ("localhost", 8200), ("localhost", 1))
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(lambda _: run.check("localhost", pinned, key), range(2)))
    assert sorted(codes) == [0, 1]
    for args in (["-u", "root", "/usr/bin/id"], ["-u", "nobody", "/usr/bin/dpkg-query", "-W", "sudo"]):
        assert subprocess.run(["runuser", "-u", "homelab-ops", "--", "sudo", "-n", *args],
                              capture_output=True).returncode != 0
    records = list(Path("/var/lib/homelab-access").iterdir())
    assert len(records) == 3
    for record in records:
        assert run.re.fullmatch(r"(package|database) consumed \d+\nok \d+\n", record.read_text())
    print("Expiry, pinned key, restricted principal, PTY/forwarding, sudo, concurrent replay and audit passed.")


if __name__ == "__main__":
    with subprocess.Popen(["vault", "server", "-dev", "-dev-tls", "-dev-no-store-token",
                           "-dev-tls-cert-dir=/run/tls"],
                          env={**os.environ, "VAULT_DEV_ROOT_TOKEN_ID": ROOT},
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as vault:
        try:
            tests()
        finally:
            vault.terminate()
