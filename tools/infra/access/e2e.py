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

import approve
import paramiko
import run

BASE = "https://localhost:8200"
ROOT = secrets.token_hex(32)
credentials = {ROOT.encode()}
os.environ["SSL_CERT_FILE"] = "/run/tls/vault-ca.pem"
logging.disable(logging.CRITICAL)


def admin(path, body):
    return run.post(BASE, path, body, ROOT)


def token(ttl="60s", policy="approve"):
    value = admin("auth/token/create", {"policies": [policy], "no_default_policy": True,
                                       "num_uses": 1, "ttl": ttl})["auth"]["client_token"]
    credentials.add(value.encode())
    return value


def denied(func, *args):
    try:
        func(*args)
    except (HTTPError, ValueError, paramiko.SSHException):
        return
    raise AssertionError(func.__name__)


def issue(action="package", ttl="60s"):
    key = run.ephemeral_key()
    identifier = str(uuid.uuid4())
    public = key.get_name() + " " + key.get_base64()
    grant = f"{identifier}:{action}:{int(time.time()) + 60}"
    single = token(policy="install" if action == "install-pg16" else "approve")
    wrapped = approve.sign(BASE, single, public, grant, ttl, action)
    credentials.add(wrapped.encode())
    denied(approve.sign, BASE, single, public, grant)
    cert = run.post(BASE, "sys/wrapping/unwrap", {}, wrapped)["data"]["signed_key"]
    denied(run.post, BASE, "sys/wrapping/unwrap", {}, wrapped)
    denied(run.attach, cert, key, str(uuid.uuid4()), action)
    denied(run.attach, cert, key, identifier, "changed")
    denied(run.attach, cert, run.ephemeral_key(), identifier, action)
    key.load_certificate(cert)
    return key, identifier


def cli(action, identifier, expected, *, change=None, invalid=None):
    with subprocess.Popen([sys.executable, "-I", "run.py", action, identifier],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True) as client:
        request = client.stdout.readline().split()
        assert len(request) == 4 and request[:3] == [action, identifier, "ssh-ed25519"]
        if change == "action":
            request[0] = "database"
        elif change == "id":
            request[1] = str(uuid.uuid4())
        elif change == "key":
            request[3] = run.ephemeral_key().get_base64()
        if invalid is None:
            signer = subprocess.run([sys.executable, "-I", "approve.py", *request],
                                    input=token(policy="install" if request[0] == "install-pg16" else "approve") + "\n",
                                    capture_output=True, text=True, timeout=8)
            assert signer.returncode == 0 and not signer.stderr
            wrapped = signer.stdout.strip()
            credentials.add(wrapped.encode())
        else:
            wrapped = invalid
        output, errors = client.communicate(wrapped + "\n", timeout=180)
        assert client.returncode == expected and not errors
        messages = {0: "Package installed." if action == "install-pg16" else "Status confirmed.",
                    1: "Request refused.", 2: "Install refused or failed."}
        assert output == messages[expected] + "\n"


def install_tests(pinned):
    action = "install-pg16"
    identifier = str(uuid.uuid4())
    key = run.ephemeral_key()
    body = {"public_key": "ssh-ed25519 " + key.get_base64(), "valid_principals": "homelab-install",
            "key_id": f"{identifier}:{action}:{int(time.time()) + 60}", "ttl": "60s"}
    denied(run.post, BASE, "homelab-ssh/sign/install", body, token(), "60s")
    denied(run.post, BASE, "homelab-ssh/sign/status", body, token(), "60s")
    body["valid_principals"] = "homelab-ops"
    denied(run.post, BASE, "homelab-ssh/sign/status", body, token(policy="install"), "60s")
    wrap = run.post(BASE, "homelab-ssh/sign/status", body, token(), "60s")["wrap_info"]["token"]
    credentials.add(wrap.encode())
    cert = run.post(BASE, "sys/wrapping/unwrap", {}, wrap)["data"]["signed_key"]
    denied(run.attach, cert, key, identifier, action)
    key.load_certificate(cert)
    for user in ("homelab-ops", "homelab-install"):
        denied(run.connect, "localhost", pinned, key, user)

    package = Path("/usr/lib/postgresql/16/bin/postgres")
    assert not package.exists()
    state = Path("/var/lib/homelab-access")
    existing = Path("/etc/postgresql/fixture-existing.conf")
    existing.parent.mkdir(exist_ok=True)
    existing.write_bytes(b"retain-before-install")
    blocked = str(uuid.uuid4())
    cli(action, blocked, 2)
    assert existing.read_bytes() == b"retain-before-install" and not package.exists()
    existing.unlink()  # Remove only the fixture-owned sentinel.
    for args in (["/usr/bin/dpkg", "--version"], ["/usr/bin/id"],
                 ["/usr/local/libexec/homelab-install-pg16", "other.deb"]):
        assert subprocess.run(["runuser", "-u", "homelab-install", "--", "sudo", "-n", *args],
                              capture_output=True).returncode != 0
    install_key, scoped = issue(action)
    with run.connect("localhost", pinned, install_key, "homelab-install") as transport:
        with transport.open_session() as channel:
            channel.exec_command(f"{scoped}:{action} other.deb")
            assert channel.recv_exit_status() == 1
    assert not (state / scoped).exists()
    cli(action, identifier, 0)
    cli(action, identifier, 1)
    cli("package", identifier, 1)
    assert (state / identifier).read_text().startswith("install-pg16 consumed ")
    assert package.exists()
    assert subprocess.check_output(["dpkg-query", "-W", "-f=${Version}", "postgresql-16"]) == b"16.16-0ubuntu0.24.04.1"
    assert not subprocess.check_output(["pg_lsclusters", "--no-header"])
    assert not list(Path("/run/postgresql").glob(".s.PGSQL.*"))
    assert all(p.read_text().strip() != "postgres" for p in Path("/proc").glob("[0-9]*/comm"))
    for base in ("/etc/postgresql", "/var/lib/postgresql"):
        assert not (Path(base) / "16/main").exists()
    subprocess.run(["bash", "start-test-db.sh"], check=True)
    data = Path("/tmp/pg/PG_VERSION")
    config = Path("/tmp/pg/postgresql.conf")
    pid = Path("/tmp/pg/postmaster.pid")
    sql = ["runuser", "-u", "postgres", "--", "psql", "-XAt", "-v", "ON_ERROR_STOP=1", "-c"]
    subprocess.run([*sql, "CREATE TABLE keep_row AS SELECT 37 AS n"], check=True, capture_output=True)
    before = [p.read_bytes() for p in (data, config, pid)]
    previous = str(uuid.uuid4())
    cli(action, previous, 2)
    assert before == [p.read_bytes() for p in (data, config, pid)]
    assert subprocess.check_output([*sql, "SELECT n FROM keep_row"]) == b"37\n"
    assert sum(" install postgresql-16:amd64 " in line for line in
               Path("/var/log/dpkg.log").read_text().splitlines()) == 1
    print("Approved offline installation, distinct signing roles, no auto-start, replay and preservation passed.", flush=True)
    return {identifier, blocked, previous}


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
    admin("homelab-ssh/roles/install", json.loads(Path("install/role.json").read_text()))
    admin("sys/policies/acl/install", {"policy": Path("install/approve.hcl").read_text()})
    subprocess.run(["/usr/sbin/sshd", "-f", "/run/fixture-sshd.conf"], check=True)
    pinned = paramiko.HostKeys("/etc/homelab-access/known_hosts")["[localhost]:2222"]["ssh-ed25519"]
    denied(run.post, BASE, "auth/token/create", {}, token())
    denied(run.post, BASE, "homelab-ssh/sign/status", {}, token())
    identifier = str(uuid.uuid4())
    for change in ("action", "id", "key"):
        cli("package", identifier, 1, change=change)
    assert not any(Path("/var/lib/homelab-access").iterdir())
    install_ids = install_tests(pinned)
    cli("package", identifier, 0)
    cli("install-pg16", identifier, 1)
    cli("database", identifier, 1)
    console_id = str(uuid.uuid4())
    console = subprocess.run(["bash", "console.sh", "database", console_id],
                             input=token() + "\n", text=True, capture_output=True, timeout=15)
    assert console.returncode == 0 and console.stdout == "Status confirmed.\n"
    assert run.re.fullmatch(rf"Review: database {console_id} ssh-ed25519 [A-Za-z0-9+/=]+\n",
                            console.stderr)
    cli("package", str(uuid.uuid4()), 1, invalid="invalid-fixture-value")
    print("Fixed PG16 package and database checks, invalid token and duplicate ID passed.", flush=True)

    public = "ssh-ed25519 " + run.ephemeral_key().get_base64()
    grant = f"{uuid.uuid4()}:package:{int(time.time()) + 60}"
    body = {"public_key": public, "valid_principals": "homelab-ops", "key_id": grant}
    expired = run.post(BASE, "homelab-ssh/sign/status", body, token(), "1s")["wrap_info"]["token"]
    credentials.add(expired.encode())
    denied(approve.sign, BASE, expired, public, grant)
    expired_signer = token("1s")
    short_key, _ = issue(ttl="1s")
    time.sleep(2)
    cli("package", str(uuid.uuid4()), 1, invalid=expired)
    denied(approve.sign, BASE, expired_signer, public, grant)
    denied(run.connect, "localhost", pinned, short_key)
    key, bound_id = issue()
    assert run.check("localhost", pinned, key, bound_id, "database") == 1
    assert run.check("localhost", pinned, key, str(uuid.uuid4()), "package") == 1
    denied(run.connect, "localhost", run.ephemeral_key(), key)
    denied(run.connect, "localhost", pinned, run.ephemeral_key())
    denied(run.connect, "localhost", pinned, issue("other")[0])
    with run.connect("localhost", pinned, key) as transport:
        with transport.open_session() as channel:
            denied(channel.get_pty)
        with transport.open_session() as channel:
            channel.exec_command("unapproved argument")
            assert channel.recv_exit_status() == 1
        denied(transport.open_channel, "direct-tcpip", ("localhost", 8200), ("localhost", 1))
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        codes = list(pool.map(lambda _: run.check("localhost", pinned, key, bound_id, "package"), range(2)))
    assert sorted(codes) == [0, 1]
    for args in (["-u", "root", "/usr/bin/id"], ["-u", "nobody", "/usr/bin/dpkg-query", "-W", "sudo"]):
        assert subprocess.run(["runuser", "-u", "homelab-ops", "--", "sudo", "-n", *args],
                              capture_output=True).returncode != 0
    records = list(Path("/var/lib/homelab-access").iterdir())
    records = [r for r in records if r.name not in install_ids]
    assert len(records) == 3
    for record in records:
        assert run.re.fullmatch(r"(package|database) consumed \d+\nok \d+\n", record.read_text())
    for root in ("/fixture", "/var/log", "/var/empty", "/root", "/home",
                 "/etc/homelab-access", "/var/lib/homelab-access"):
        for path in Path(root).rglob("*"):
            if path.is_file() and not path.is_symlink():
                data = path.read_bytes()
                assert all(secret not in data for secret in credentials)
    print("Wrapped scope/key binding, console pipe and fixture credential scan passed.")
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
