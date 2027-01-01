"""Real Vault/sshd/sudo/PG with loopback and a foreground sshd in place of systemd."""
import json
from contextlib import suppress
from unittest.mock import patch
import uuid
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
    fail = None

    def listening():
        try:
            with commission.socket.create_connection((host.IP, 2222), timeout=.2):
                return [host.IP + ":2222"]
        except ConnectionRefusedError:
            return []

    def call(*args):
        nonlocal proc, fail
        if args[:2] == ("ssh-keygen", "-lf") and fail == "fingerprint":
            fail = None
            raise ValueError("injected fingerprint failure")
        if args[0] == "ss":
            return f"pid={proc.pid}," if proc and listening() else ""
        if args[0] != "systemctl":
            return real_call(*args)
        if args[1] == "enable":
            if proc:
                return ""
            proc = subprocess.Popen(["/usr/sbin/sshd", "-D", "-e", "-f", str(host.CFG / "sshd.conf")],
                                    stderr=subprocess.DEVNULL, start_new_session=True)
            return ""
        if args[1] == "disable":
            if proc:
                # sshd sessions may create new process groups; emulate systemd's
                # dedicated control-group stop in the container process adapter.
                def descendants(pid):
                    children = Path(f"/proc/{pid}/task/{pid}/children")
                    for child in children.read_text().split() if children.exists() else ():
                        yield from descendants(int(child))
                        yield int(child)
                for child in list(descendants(proc.pid)):
                    with suppress(ProcessLookupError):
                        os.kill(child, signal.SIGTERM)
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait()
            proc = None
            return ""
        if args[1] == "show":
            return {"LoadState": "not-found", "FragmentPath": str(host.UNIT),
                    "MainPID": ("1" if fail == "pid" else str(proc.pid)) if proc else "0",
                    "ControlGroup": "", "UnitFileState": "enabled" if proc else "disabled",
                    "ActiveState": "active" if proc else "inactive", "DropInPaths": ""}[args[3]]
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
            if step == "apply":
                pin = host.host_public()
                # main() owns rollback even before the session supervisor records active.
                fail = "pid"
                try:
                    host.session([str(ca), fp])
                except ValueError as error:
                    assert str(error) == "unexpected listener owner"
                else:
                    raise AssertionError("post-start failure accepted")
                fail = None
                host.check_revoked(ca.read_text().strip())
                fail = "fingerprint"
                try:
                    host.main(["resume", str(ca), fp])
                except ValueError as error:
                    assert str(error) == "injected fingerprint failure"
                else:
                    raise AssertionError("late resume failure accepted")
                host.check_revoked(ca.read_text().strip())
                host.main(["resume", str(ca), fp])
            if step == "pause":
                retained = {p.name: p.read_bytes() for p in host.STATE.iterdir()}
                assert len(retained) == 2
                entry = host.STATE / next(iter(retained))
                saved = host.CFG / "fixture-saved-record"
                baseline = (host.CFG / "paused").read_bytes()
                def reject_history(mode):
                    try:
                        host.main([mode, str(ca), fp])
                    except ValueError:
                        assert not listening() and not host.SUDO.exists()
                        assert (host.CFG / "paused").read_bytes() == baseline
                    else:
                        raise AssertionError("changed audit history accepted")

                entry.rename(saved)
                reject_history("resume")
                reject_history("pause")
                entry.symlink_to(saved)
                reject_history("resume")
                entry.unlink()
                os.mkfifo(entry, 0o600)
                reject_history("resume")
                entry.unlink()
                saved.rename(entry)
                os.link(entry, saved)
                reject_history("resume")
                saved.unlink()
                entry.write_bytes(b"modified")
                reject_history("resume")
                entry.write_bytes(retained[entry.name])
                # A foreign sudo file must survive a refused resume.
                host.SUDO.write_text("# foreign resource\n")
                try:
                    host.main(["resume", str(ca), fp])
                except ValueError:
                    assert not listening() and host.SUDO.read_text() == "# foreign resource\n"
                else:
                    raise AssertionError("foreign sudoers accepted")
                host.SUDO.unlink()
            if step == "resume":
                assert host.host_public() == pin
                assert retained == {p.name: p.read_bytes() for p in host.STATE.iterdir()}
            for user, cmd in (("nobody", ["dpkg-query", "-W", "-f=${db:Status-Status}", "postgresql-16"]),
                              ("postgres", ["/usr/lib/postgresql/16/bin/pg_isready", "-q", "-h", "/var/run/postgresql", "-p", "5432"])):
                r = subprocess.run(["runuser", "-u", host.USER, "--", "sudo", "-n", "-u", user, *cmd],
                                   capture_output=True)
                assert r.returncode == (1 if step == "pause" else 0)
            print("completed " + step, flush=True)
        sys.stdin.read()
        # A failed first scan must still withdraw all privileges, and a retry
        # cannot silently establish a later baseline for the incomplete receipt.
        bad = host.STATE / str(uuid.uuid4())
        bad.symlink_to(host.CFG / "managed")
        for mode in ("pause", "pause", "resume"):
            try:
                host.main([mode, str(ca), fp])
            except ValueError:
                host.check_revoked(ca.read_text().strip())
                bad.unlink(missing_ok=True)
            else:
                raise AssertionError("invalid or incomplete audit snapshot accepted")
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
            session = None
            key = commission.run.ephemeral_key()
            pinned = None
            probe = commission.paused_probe

            def confirm(request):
                nonlocal session, pinned
                if session is None:
                    identifier = str(uuid.uuid4())
                    wrap = commission.approve.sign(BASE, OWNER.issue(), "ssh-ed25519 " + key.get_base64(),
                                                   f"{identifier}:package:{int(time.time()) + 60}")
                    cert = commission.run.post(BASE, "sys/wrapping/unwrap", {}, wrap)["data"]["signed_key"]
                    commission.run.attach(cert, key, identifier, "package")
                    pinned = commission.run.paramiko.HostKeys(str(host.CFG / "known_hosts"))[
                        f"[{host.IP}]:2222"]["ssh-ed25519"]
                    session = commission.run.connect(host.IP, pinned, key)
                return True

            def revoked(owner, signer, address):
                probe(owner, signer, address)
                assert not session.is_active()
                # Even if an operator starts sshd with the paused configuration,
                # the same previously accepted certificate must be refused.
                daemon = subprocess.Popen(["/usr/sbin/sshd", "-D", "-p", "2223", "-f", str(host.CFG / "sshd.conf")])
                try:
                    for _ in range(40):
                        try:
                            with commission.run.connect(host.IP, pinned, key, port=2223):
                                raise AssertionError("revoked certificate accepted")
                        except ConnectionRefusedError:
                            time.sleep(.05)
                        except commission.run.paramiko.AuthenticationException:
                            break
                    else:
                        raise AssertionError("paused-config test listener unavailable")
                finally:
                    daemon.terminate()
                    daemon.wait()

            with patch.object(commission, "paused_probe", revoked):
                commission.drill(OWNER, ctl, host.IP, confirm)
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
