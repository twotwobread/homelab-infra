"""Supply one KV v2 version with check-and-set and no secret in process arguments."""
import argparse
import base64
import binascii
import getpass
import json
import os
import subprocess
import sys
import warnings
from urllib.parse import quote, urlencode

VAULT = "https://nika.tail132c0e.ts.net:8200"


def api_fields(password, signing_key):
    # Accept standard and URL-safe base64, with or without padding.
    try:
        unpadded = signing_key.rstrip("=")
        raw = base64.b64decode(unpadded + "=" * (-len(unpadded) % 4),
                               altchars=b"-_", validate=True)
        canonical = base64.b64encode(raw).decode()
        if signing_key not in {canonical, canonical.rstrip("="),
                               base64.urlsafe_b64encode(raw).decode(),
                               base64.urlsafe_b64encode(raw).decode().rstrip("=")}:
            raise ValueError
    except (ValueError, binascii.Error):
        raise ValueError("AUTH_TOKEN_SECRET must be base64") from None
    if len(raw) < 32:
        raise ValueError("AUTH_TOKEN_SECRET needs at least 32 decoded bytes")
    if not password or "\x00" in password:
        raise ValueError("invalid DB password")
    query = urlencode({"sslmode": "verify-full", "sslrootcert": "/etc/chit/db/ca.crt"}, safe="/")
    return {"DATABASE_URL": f"postgresql://chit_api:{quote(password, safe='')}@chit-db.internal:5432/chit?{query}",
            "AUTH_TOKEN_SECRET": signing_key}


def ghcr_fields(username, token):
    if not username.strip() or ":" in username or not token.strip():
        raise ValueError("invalid GHCR credentials")
    return {"username": username, "token": token}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scope", choices=["api", "ghcr"])
    parser.add_argument("--cas", type=int, required=True, help="expected KV version, 0 for first creation")
    args = parser.parse_args()
    if args.cas < 0 or os.environ.get("VAULT_ADDR") != VAULT or os.getenv("VAULT_SKIP_VERIFY"):
        parser.error("verify VAULT_ADDR, TLS verification and expected KV version")
    warnings.simplefilter("error", getpass.GetPassWarning)
    if args.scope == "api":
        fields = api_fields(getpass.getpass("chit_api password: "), getpass.getpass("stable base64 signing key: "))
    else:
        fields = ghcr_fields(getpass.getpass("GHCR username: "), getpass.getpass("GHCR read token: "))
    result = subprocess.run(["vault", "kv", "put", "-mount=homelab-chit", f"-cas={args.cas}",
                             f"prod/{args.scope}", "-"], input=json.dumps(fields).encode(),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode:
        sys.exit("KV write failed. Check mount, access and current version before retry.")
    print("KV version written.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, EOFError, getpass.GetPassWarning) as error:
        sys.exit(str(error))
