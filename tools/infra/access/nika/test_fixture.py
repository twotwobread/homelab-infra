"""Real Vault/sshd/sudo/PG with loopback and a foreground sshd in place of systemd."""
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import time
from urllib.error import URLError

import commission
import host
import vault_owner as vault

BASE = "https://localhost:8200"
ROOT = secrets.token_hex(32)
OWNER = vault.Owner(BASE, ROOT, Path("/tmp/owner-receipt"))
host.IP = "127.0.0.1"
host.VAULT = BASE
os.environ["SSL_CERT_FILE"] = "/run/tls/vault-ca.pem"


def control():
    # Only the process manager and network identity differ from the production host.
    real_call = host.call
    proc = None

    def listening():
        try:
            with commission.socket.create_connection((host.IP, 2222), timeout=.2):
                return [host.IP + ":2222"]
        except ConnectionRefusedError:
            return []

    def call(*args):
        nonlocal proc
        if args[0] == "ss":
            return f"pid={proc.pid}," if proc and listening() else ""
        if args[0] != "systemctl":
            return real_call(*args)
        if args[1] == "enable":
            proc = subprocess.Popen(["/usr/sbin/sshd", "-D", "-e", "-f", str(host.CFG / "sshd.conf")],
                                    stderr=subprocess.DEVNULL, start_new_session=True)
            return ""
        if args[1] == "disable":
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait()
            proc = None
            return ""
        if args[1] == "show":
            return {"LoadState": "not-found", "FragmentPath": str(host.UNIT),
                    "MainPID": str(proc.pid) if proc else "0", "DropInPaths": ""}[args[3]]
        assert args[1] in {"is-active", "daemon-reload"}
        return ""

    host.call = call
    host.listeners = listening
    host.site = host.check_primary
    host.UNIT.parent.mkdir(exist_ok=True, parents=True)
    subprocess.run(["chown", "-R", "root:root", "/fixture"], check=True)
    subprocess.run(["chmod", "-R", "go-w", "/fixture"], check=True)
    subprocess.run(["/usr/sbin/sshd"], check=True)
    ca = Path("/tmp/public-ca")
    digest = commission.hashlib.sha256(commission.base64.b64decode(ca.read_text().split()[1])).digest()
    fp = "SHA256:" + commission.base64.b64encode(digest).decode().rstrip("=")
    try:
        for step in ("apply", "pause", "resume"):
            if step != "apply":
                assert input() == step
            host.main([step, str(ca), fp])
            if step == "apply":
                host.main(["check", str(ca), fp])
                try:
                    host.create(ca.read_text().strip())
                except ValueError:
                    pass
                else:
                    raise AssertionError("resource collision accepted")
            print("completed " + step, flush=True)
        sys.stdin.read()
    finally:
        if proc:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait()


def tests():
    for _ in range(150):
        try:
            if Path(os.environ["SSL_CERT_FILE"]).is_file() and OWNER.api("GET", "sys/health"):
                break
        except URLError:
            pass
        time.sleep(.1)
    ca = OWNER.bootstrap()
    assert OWNER.bootstrap() == ca and ca.startswith("ssh-ed25519 ")
    Path("/tmp/public-ca").write_text(ca)
    issued = OWNER.api("POST", "auth/token/create/" + vault.NAME, {"policies": [vault.NAME], "ttl": "10m"})
    actual = OWNER.api("POST", "auth/token/lookup-accessor", {"accessor": issued["auth"]["accessor"]})["data"]
    assert actual["policies"] == [vault.NAME] and actual["num_uses"] == 1 and 0 < actual["ttl"] <= 60
    OWNER.api("POST", "auth/token/revoke-accessor", {"accessor": issued["auth"]["accessor"]})
    previous = OWNER.api("GET", vault.POLICY)["data"]["policy"]
    OWNER.api("POST", vault.POLICY, {"policy": previous + "\n# drift"})
    try:
        OWNER.bootstrap()
    except ValueError:
        pass
    else:
        raise AssertionError("Vault conflict accepted")
    OWNER.api("POST", vault.POLICY, {"policy": previous})
    assert OWNER.verify()["ca"] == ca
    with subprocess.Popen([sys.executable, "-B", __file__, "control"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as ctl:
        try:
            commission.drill(OWNER, ctl, host.IP, lambda _: True)
        finally:
            ctl.stdin.close()
        assert ctl.wait() == 0
    assert not Path("/usr/local/libexec/homelab-install-pg16").exists()
    assert OWNER.data(vault.MOUNT + "/roles/install") is None
    assert ROOT not in OWNER.receipt.read_text()
    print("Nika status-only bootstrap, conflict, pause and recovery drill passed.")


if __name__ == "__main__" and len(sys.argv) == 2:
    control()
elif __name__ == "__main__":
    for path in ("/run/tls", "/run/sshd"):
        Path(path).mkdir(exist_ok=True)
    subprocess.run(["ssh-keygen", "-A"], check=True, stdout=subprocess.DEVNULL)
    Path("/etc/ssh/sshd_config").write_text("UsePAM yes\nKbdInteractiveAuthentication no\nPasswordAuthentication yes\n")
    subprocess.run(["python3", "-I", "install/helper"], check=True)
    subprocess.run(["bash", "start-test-db.sh"], check=True)
    with subprocess.Popen(["vault", "server", "-dev", "-dev-tls", "-dev-no-store-token",
                           "-dev-tls-cert-dir=/run/tls"], env={**os.environ, "VAULT_DEV_ROOT_TOKEN_ID": ROOT},
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
        try:
            tests()
        finally:
            proc.terminate()
