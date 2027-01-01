"""Operator-only signer. Deliver the wrapped response through a private pipe."""
import os
import resource
import stat
import sys
import time
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

sys.path.append(str(Path(__file__).resolve().parent))
from run import account, post, request_scope, secret, site_config


def sign(base, token, public, grant, ttl="60s", action="package"):
    role = "install" if action == "install-pg16" else "status"
    body = {"public_key": public, "valid_principals": account(action), "key_id": grant, "ttl": ttl}
    return post(base, f"homelab-ssh/sign/{role}", body, token, "60s")["wrap_info"]["token"]


def main(args):
    if len(args) != 4 or not stat.S_ISFIFO(os.fstat(1).st_mode):
        raise ValueError
    action, identifier = request_scope(args[:2])
    public = " ".join(args[2:]).encode("ascii")
    key = serialization.load_ssh_public_key(public)
    if not isinstance(key, Ed25519PublicKey) or public != key.public_bytes(
            serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH):
        raise ValueError
    site = site_config()
    token = secret(f"Sign {action} {identifier} for {site['host']} (operator Vault token): ")
    grant = f"{identifier}:{action}:{int(time.time()) + 60}"
    print(sign(site["vault"], token, public.decode(), grant, action=action))


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.environ.pop("SSLKEYLOGFILE", None)
    try:
        main(sys.argv[1:])
    except Exception:
        sys.exit("Approval refused.")
