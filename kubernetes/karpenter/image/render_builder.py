"""Render public-only EC2 cloud-init shell. Does not run the payload."""
import argparse
import base64
import gzip
import io
from pathlib import Path
import re
import sys
import tarfile
import install

HERE = Path(__file__).resolve().parent
PACKAGES = {
    "k3s": ("https://github.com/k3s-io/k3s/releases/download/v1.36.5%2Bk3s1/k3s",
            "d73847bcd3c5fccef0115b372e2f9a91f3032dc84bbf71518a4617565294d313"),
    "ts.tgz": ("https://pkgs.tailscale.com/stable/tailscale_1.96.4_amd64.tgz",
               "a1cba18826b1f91cb25ef7f5b8259b5258339b42db7867af9269e21829ea78cc"),
    "aws.zip": ("https://awscli.amazonaws.com/awscli-exe-linux-x86_64-2.41.2.zip",
                "2db6f80635cf554a506f3b3c1d070937b87526193fb37e0ac80c8705398219da"),
}


def archive():
    files = {f"bootstrap/{name}": (install.SOURCE / name).read_bytes() for name in (
        "bootstrap.py", "homelab-worker-bootstrap", "homelab-worker.service",
        "tailscaled-volatile.conf")}
    files.update({"mounts/" + name: content for name, content in install.mount_units()})
    files["extract_aws.py"] = (HERE / "extract_aws.py").read_bytes()
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return base64.encodebytes(gzip.compress(stream.getvalue(), mtime=0)).decode()


def render(account, ca, run):
    if not (re.fullmatch("[0-9]{12}", account) and re.fullmatch("[a-f0-9]{64}", ca)
            and ca != "0"*64 and re.fullmatch("[a-zA-Z0-9_-]{1,64}", run)):
        raise ValueError("invalid public parameters")
    fetch = "\n".join(f"fetch {name} '{url}' {sha}" for name, (url, sha) in PACKAGES.items())
    payload = (HERE / "builder.sh.in").read_text()
    for key, value in {"ACCOUNT": account, "CA": ca, "RUN": run,
                       "ARCHIVE": archive(), "FETCH": fetch}.items():
        payload = payload.replace("@" + key + "@", value)
    if len(payload.encode()) > 16384:
        raise ValueError("EC2 raw user-data limit exceeded")
    return payload


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--account", required=True)
    p.add_argument("--ca-sha256", required=True)
    p.add_argument("--run", required=True)
    args = p.parse_args()
    try:
        sys.stdout.buffer.write(render(args.account, args.ca_sha256, args.run).encode())
    except ValueError as error:
        p.exit(1, str(error) + "\n")
