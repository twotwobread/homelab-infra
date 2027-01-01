"""One interactive owner session. Root controls only the dedicated host service."""
import base64
import hashlib
import json
import logging
import os
from pathlib import Path
import resource
import socket
import subprocess
import sys
import tempfile
import time
import uuid
import warnings
from urllib.error import HTTPError

HERE = Path(__file__).resolve().parent
sys.path.extend([str(HERE), str(HERE.parent)])
import approve
import run
import vault_owner as vault


def accept(message):
    with open("/dev/tty", "w") as output, open("/dev/tty") as response:
        print(message + "\nType YES to approve: ", end="", file=output, flush=True)
        return response.readline().strip() == "YES"


def query(owner, action, confirm=accept, probe=False):
    identifier = str(uuid.uuid4())
    with subprocess.Popen([sys.executable, "-I", str(HERE.parent / "run.py"),
                           *(["--check-primary"] if probe else []), action, identifier],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as client:
        try:
            request = client.stdout.readline().split()
            vault.require(len(request) == 4 and request[:3] == [action, identifier, "ssh-ed25519"],
                          "invalid executor request")
            vault.require(confirm("Review nika " + " ".join(request)), "approval declined")
            signer = subprocess.run([sys.executable, "-I", str(HERE.parent / "approve.py"), *request],
                                    input=owner.issue() + "\n", text=True, stdout=subprocess.PIPE,
                                    timeout=15, check=True)
            output, _ = client.communicate(signer.stdout, timeout=25)
            vault.require(client.returncode == 0 and output == "Status confirmed.\n", "status check failed")
            print(action, identifier, "confirmed", flush=True)
        finally:
            if client.poll() is None:
                client.kill()


def barrier(process, step):
    for line in process.stdout:
        if line.rstrip() == "completed " + step:
            return
        print(line.rstrip(), flush=True)  # The root helper emits a public host-key fingerprint.
    raise ValueError("host control stopped")


def paused_probe(owner, signer, address):
    owner.verify(suspended=True)
    try:
        with socket.create_connection((address, 2222), timeout=3):
            raise ValueError("paused listener still reachable")
    except ConnectionRefusedError:
        pass
    key = run.ephemeral_key()
    try:
        approve.sign(owner.base, signer, "ssh-ed25519 " + key.get_base64(),
                     f"{uuid.uuid4()}:package:0")
    except HTTPError as error:
        if error.code in (400, 403, 404):
            return
        raise
    raise ValueError("paused Vault still signs")


def drill(owner, process, address, confirm=accept):
    barrier(process, "apply")
    query(owner, "package", confirm, probe=True)
    query(owner, "database", confirm)
    probe_token = owner.issue()
    process.stdin.write("pause\n")
    process.stdin.flush()
    barrier(process, "pause")
    owner.verify()
    owner.api("DELETE", vault.SIGN)
    paused_probe(owner, probe_token, address)
    print("Dedicated listener and signing paused. Waiting for pre-pause 60s grants to expire.", flush=True)
    time.sleep(61)
    owner.verify(suspended=True)
    owner.api("POST", vault.SIGN, json.loads((vault.FILES / "role.json").read_text()))
    owner.verify()
    process.stdin.write("resume\n")
    process.stdin.flush()
    barrier(process, "resume")
    query(owner, "package", confirm)


def main():
    vault.require(os.geteuid() != 0 and socket.gethostname().split(".")[0] == "nika",
                  "run as the unprivileged owner on nika")
    vault.require(accept("Confirm a working independent administrator recovery login on nika."),
                  "bootstrap declined")
    owner = vault.authenticate()
    public = owner.bootstrap().strip()
    digest = hashlib.sha256(base64.b64decode(public.split()[1], validate=True)).digest()
    fingerprint = "SHA256:" + base64.b64encode(digest).decode().rstrip("=")
    vault.require(accept(f"Verify Vault CA {fingerprint} before installing the dedicated listener."),
                  "bootstrap declined")
    with tempfile.TemporaryDirectory() as directory:
        ca = Path(directory) / "ca.pub"
        ca.write_text(public + "\n")
        # sudo authenticates on the controlling terminal. Its stdin is the fixed step protocol.
        with subprocess.Popen(["/usr/bin/sudo", "/usr/bin/python3", "-I", str(HERE / "host.py"),
                               "session", str(ca), fingerprint],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                              env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"}) as process:
            try:
                drill(owner, process, "100.64.29.60")
                process.stdin.write("finish\n")
                process.stdin.flush()
            finally:
                process.stdin.close()
            vault.require(process.wait() == 0, "host session failed")


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.environ.pop("SSLKEYLOGFILE", None)
    warnings.simplefilter("error", vault.getpass.GetPassWarning)
    logging.disable(logging.CRITICAL)
    try:
        main()
    except (ValueError, OSError, KeyError, subprocess.SubprocessError):
        sys.exit("Commissioning stopped. Check the dedicated host and Vault states before recovery.")
