#!/usr/bin/env python3
"""Stage a single-use worker into a private, unbooted Ubuntu image. No chroot."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys

SOURCE = Path(__file__).resolve().parents[1] / "bootstrap"
UNITS = "/etc/systemd/system"
BINARIES = ("/usr/local/bin/k3s", "/usr/bin/tailscale", "/usr/sbin/tailscaled",
            "/usr/local/bin/aws")
AWS_DIST = "/opt/homelab/aws/dist/aws"
DATA = "/run/homelab-agent"
STORE = "/var/lib/homelab-containerd"
RAM = {DATA: 384, "/etc/rancher/node": 1, "/var/lib/kubelet": 64, "/var/lib/tailscale": 16}
BIND = DATA + "/agent/containerd"
CONFIG = "/etc/homelab/worker.json"


def check(value):
    if not value:
        raise ValueError("unsafe or unsupported image input")


def validate_config(cfg):
    check(set(cfg) == {"account", "serverIPv4", "caSHA256", "runtimeKubeconfigApproved", "sha256"})
    check(re.fullmatch("[0-9]{12}", cfg["account"]))
    check(cfg["serverIPv4"] == "172.30.1.70" and cfg["runtimeKubeconfigApproved"] is True)
    check(set(cfg["sha256"]) == set(BINARIES))
    for value in [cfg["caSHA256"], *cfg["sha256"].values()]:
        check(re.fullmatch("[a-f0-9]{64}", value) and value != "0" * 64)


def image_path(root, name):
    # All names are constants. Never follow even a dangling image symlink.
    path = root
    for part in Path(name).parts[1:]:
        path /= part
        check(not path.is_symlink())
        if path.exists():
            st = path.stat()
            check(st.st_uid == os.geteuid() and not st.st_mode & 0o022)
    return path


def elf(path):
    check(path.is_file() and path.stat().st_mode & 0o100)
    with path.open("rb") as binary:
        header = binary.read(20)
        check(header[:6] == b"\x7fELF\x02\x01" and header[18:20] == b"\x3e\x00")
        binary.seek(0)
        return hashlib.file_digest(binary, "sha256").hexdigest()


def inspect(root, cfg):
    check(sys.version_info >= (3, 11) and root.is_absolute() and root != Path("/"))
    check(root.is_dir() and root.resolve(strict=True) == root and not root.samefile("/"))
    check(root.stat().st_uid == os.geteuid() and not root.stat().st_mode & 0o022)
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        mount = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), line.split()[4])
        check(root not in Path(mount).parents)
    validate_config(cfg)
    for name in ("/etc/rancher", "/var/lib/rancher", "/etc/kubernetes", "/root/.kube",
                 "/root/.aws", "/etc/homelab", "/etc/default/k3s", "/etc/default/k3s-agent",
                 UNITS + "/k3s.service", UNITS + "/k3s-agent.service",
                 UNITS + "/tailscaled.service", UNITS + "/tailscaled.service.d"):
        check(not image_path(root, name).exists())
    for name in (*RAM, STORE, "/var/lib/cloud/instances", "/run/k3s"):
        path = image_path(root, name)
        check(not path.exists() or not any(path.iterdir()))
    fstab = image_path(root, "/etc/fstab")
    if fstab.exists():
        for line in fstab.read_text().splitlines():
            fields = line.partition("#")[0].split()
            if fields:
                check(len(fields) >= 3 and fields[2] != "swap")
                check(fields[1] in ("/", "/boot", "/boot/efi"))
    release = image_path(root, "/usr/lib/os-release").read_text().splitlines()
    check("ID=ubuntu" in release and 'VERSION_ID="24.04"' in release)
    check(image_path(root, "/usr/lib/systemd/system/tailscaled.service").is_file())
    elf(image_path(root, "/usr/bin/python3.12"))
    check((root / "usr/bin/python3").readlink() == Path("python3.12"))
    link = image_path(root, "/usr/local/bin") / "aws"
    for name in BINARIES:
        if name == "/usr/local/bin/aws" and link.is_symlink():
            # Inspect the literal spelling; never resolve an arbitrary link on the host.
            check(os.readlink(link) == "../../.." + AWS_DIST)
            binary = image_path(root, AWS_DIST)
        else:
            binary = image_path(root, name)
        check(elf(binary) == cfg["sha256"][name])


def mount_units():
    for target in (*RAM, BIND):
        name = target[1:].replace("-", r"\x2d").replace("/", "-") + ".mount"
        if target == BIND:
            source, fs, options = STORE, "none", "bind"
        else:
            execution = "exec" if target == DATA else "noexec"
            source, fs = "tmpfs", "tmpfs"
            options = f"mode=0700,nosuid,nodev,{execution},size={RAM[target]}M"
        # systemd automatically orders nested mounts after their parent.
        unit = (f"[Unit]\nDescription=Homelab worker {target}\n"
                f"[Mount]\nWhat={source}\nWhere={target}\nType={fs}\n"
                f"Options={options}\nDirectoryMode=0700\n")
        yield name, unit.encode()


def install(root, cfg):
    inspect(root, cfg)
    files = {
        CONFIG: (json.dumps(cfg, sort_keys=True).encode() + b"\n", 0o600),
        "/usr/local/libexec/homelab-worker.py": ((SOURCE / "bootstrap.py").read_bytes(), 0o755),
        "/usr/local/libexec/homelab-worker-bootstrap":
            ((SOURCE / "homelab-worker-bootstrap").read_bytes(), 0o755),
        UNITS + "/homelab-worker.service": ((SOURCE / "homelab-worker.service").read_bytes(), 0o644),
        UNITS + "/tailscaled.service.d/volatile.conf":
            ((SOURCE / "tailscaled-volatile.conf").read_bytes(), 0o644),
    }
    links = {}
    for name, content in mount_units():
        files[UNITS + "/" + name] = (content, 0o644)
        links[UNITS + "/local-fs.target.requires/" + name] = "../" + name
    for key in (*files, *links):
        check(not image_path(root, key).exists())
    store = image_path(root, STORE)
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    store.chmod(0o700)
    for key, (content, mode) in files.items():
        path = image_path(root, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as out:
            os.fchmod(out.fileno(), mode)
            out.write(content)
    for key, target in links.items():
        path = image_path(root, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    try:
        os.umask(0o077)
        install(args.root, json.loads(args.config.read_text()))
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        parser.exit(1, "Image installation refused or incomplete. Discard the staging image.\n")
    print("Offline worker files staged. No services started.")


if __name__ == "__main__":
    main()
