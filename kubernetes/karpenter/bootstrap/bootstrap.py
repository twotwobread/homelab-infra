#!/usr/bin/python3 -I
"""Ephemeral CPU worker. Never log subprocess output or exception details."""
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import resource
import subprocess
import sys

TS = "/usr/bin/tailscale"
K3S = "/usr/local/bin/k3s"
AWS = "/usr/local/bin/aws"
TAG = "tag:k3s-worker"
REGION = "ap-northeast-2"
SERVER = "172.30.1.70"
CONFIG = Path("/etc/homelab/worker.json")
DATA = "/run/homelab-agent"
ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
       "HOME": "/root", "TMPDIR": DATA}
AWS_ENV = {**ENV, "HOME": "/dev/null", "AWS_EC2_METADATA_V1_DISABLED": "true",
       "AWS_CONFIG_FILE": "/dev/null", "AWS_SHARED_CREDENTIALS_FILE": "/dev/null",
       "AWS_PAGER": "", "AWS_CLI_AUTO_PROMPT": "off"}
TS_DAEMON = "/usr/sbin/tailscaled"
TS_FLAGS = ["--state=mem:", "--statedir=/var/lib/tailscale", "--no-logs-no-support"]
CONTAINERD = DATA + "/agent/containerd"
VOLATILE = (DATA, "/etc/rancher/node", "/var/lib/kubelet", "/var/lib/tailscale")



def require(condition):
    if not condition:
        raise ValueError("invalid worker state")


def run(*argv, payload=b"", timeout=30):
    return subprocess.run(argv, check=True, env=AWS_ENV if argv[0] == AWS else ENV, input=payload,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=timeout).stdout.decode().strip()


def imds(method, path, headers):
    client = http.client.HTTPConnection("169.254.169.254", timeout=3)
    try:
        client.request(method, "/latest/" + path, headers=headers)
        response = client.getresponse()
        require(response.status == 200)
        return response.read(8192).decode()
    finally:
        client.close()


def identity(account):
    session = imds("PUT", "api/token", {"X-aws-ec2-metadata-token-ttl-seconds": "60"})
    require(session)
    doc = json.loads(imds("GET", "dynamic/instance-identity/document",
                          {"X-aws-ec2-metadata-token": session}))
    require(doc["accountId"] == account and doc["region"] == REGION)
    require(doc["instanceType"] == "t3.small")
    require(re.fullmatch("i-[0-9a-f]{17}", doc["instanceId"]))
    require(re.fullmatch(REGION + "[a-d]", doc["availabilityZone"]))
    return doc["instanceId"], doc["availabilityZone"]


def secret(key):
    name = "homelab/k3s/worker-bootstrap/" + key
    result = json.loads(run(AWS, "secretsmanager", "get-secret-value", "--region", REGION,
                            "--secret-id", name, "--version-stage", "AWSCURRENT",
                            "--output", "json"))
    require(result["Name"] == name and "AWSCURRENT" in result["VersionStages"])
    return json.loads(result["SecretString"])


def tail_ip(address):
    require(ipaddress.ip_address(address) in ipaddress.ip_network("100.64.0.0/10"))
    return address


def network(instance):
    state = json.loads(run(TS, "status", "--json"))
    if state["BackendState"] == "NeedsLogin":
        oauth = secret("tailscale-oauth-client")["client_secret"]
        # No OAuth URL options (including baseURL) from external input.
        require(re.fullmatch("tskey-client-[A-Za-z0-9_-]{10,256}", oauth))
        run(TS, "up", "--auth-key=file:/proc/self/fd/0", "--hostname=" + instance,
            "--advertise-tags=" + TAG, "--accept-routes", "--accept-dns=false",
            "--timeout=45s", payload=oauth.encode(), timeout=55)
        state = json.loads(run(TS, "status", "--json"))
    require(state["BackendState"] == "Running")
    peer = state["Self"]
    require(peer["HostName"] == instance and peer["Tags"] == [TAG] and peer["Online"])
    address = tail_ip(run(TS, "ip", "-4"))
    require(address in peer["TailscaleIPs"])
    return address


def start_agent(args, token):
    # Anonymous pipe on stdin. exec preserves systemd's main PID and cgroup.
    reader, writer = os.pipe()
    try:
        require(len(token) <= 512 and os.write(writer, token) == len(token))
    finally:
        os.close(writer)
    os.dup2(reader, 0, inheritable=True)
    if reader != 0:
        os.close(reader)
    with open(os.devnull, "wb") as sink:
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)
    # containerd must unpack traversable rootfs directories for non-root Pods.
    os.umask(0o022)
    os.execve(K3S, args, ENV)


def bootstrap(config):
    require(re.fullmatch("[0-9]{12}", config["account"]))
    require(config["serverIPv4"] == SERVER)
    ca = config["caSHA256"]
    require(re.fullmatch("[0-9a-f]{64}", ca))
    instance, zone = identity(config["account"])
    token = secret("k3s-agent-token")["value"]
    require(re.fullmatch("K10" + ca + "::[a-z0-9]{6}\\.[a-z0-9]{16}", token))
    address = network(instance)
    routes = json.loads(run("/usr/sbin/ip", "-j", "-4", "route", "get", SERVER))
    require(isinstance(routes, list) and len(routes) == 1)
    require(routes[0]["dst"] == SERVER and routes[0]["dev"] == "tailscale0")
    require(routes[0]["prefsrc"] == address)
    start_agent([K3S, "agent", "--token-file=/proc/self/fd/0", "--data-dir=" + DATA,
                 "--server=https://" + SERVER + ":6443", "--node-name=" + instance,
                 "--node-ip=" + address, "--flannel-iface=tailscale0",
                 "--node-taint=karpenter.sh/unregistered:NoExecute",
                 "--kubelet-arg=provider-id=aws:///" + zone + "/" + instance,
                 "--kubelet-arg=max-pods=110"], token.encode())


def mounts():
    # Independent host mounts, not systemd private directories that hide Pod mounts.
    require(len(Path("/proc/swaps").read_text().splitlines()) == 1)
    for directory in VOLATILE:
        path = Path(directory)
        require(path.resolve(strict=True) == path and path.is_dir())
        require(path.stat().st_uid == 0 and (path.stat().st_mode & 0o7777) == 0o700)
        require(run("/usr/bin/findmnt", "-n", "-o", "FSTYPE", "-M", directory) == "tmpfs")
    require("noexec" not in run("/usr/bin/findmnt", "-n", "-o", "OPTIONS",
                                "-M", DATA).split(","))
    # Keep snapshots on the encrypted root volume, outside the RAM budget.
    require(Path(CONTAINERD).resolve(strict=True) == Path(CONTAINERD))
    require(run("/usr/bin/findmnt", "-n", "-o", "FSTYPE", "-M", CONTAINERD)
            in ("ext4", "xfs"))
    require(os.path.samefile(CONTAINERD, "/var/lib/homelab-containerd"))
    require(os.stat(CONTAINERD).st_dev == os.stat("/").st_dev)


def check_daemon():
    pid = run("/usr/bin/systemctl", "show", "tailscaled.service", "-p", "MainPID", "--value")
    require(pid.isdecimal() and int(pid) > 1)
    proc = Path("/proc") / pid
    require(os.path.samefile(proc / "exe", TS_DAEMON))
    argv = (proc / "cmdline").read_bytes().decode().rstrip("\0").split("\0")
    require(argv == [TS_DAEMON, *TS_FLAGS])
    for fd in ("1", "2"):
        require(os.path.samefile(proc / "fd" / fd, "/dev/null"))


def preflight(config):
    require(config["runtimeKubeconfigApproved"] is True)
    require(sys.version_info >= (3, 11))
    mounts()
    check_daemon()
    require(not Path("/etc/rancher/k3s/config.yaml").exists())
    require(not Path("/etc/rancher/k3s/config.yaml.d").exists())
    for path in (K3S, TS, TS_DAEMON, AWS):
        with open(path, "rb") as binary:
            require(hashlib.file_digest(binary, "sha256").hexdigest() == config["sha256"][path])
    require(run(K3S, "--version").split()[2] == "v1.36.5+k3s1")
    require(run(TS, "version").split()[0] == "1.96.4")
    require(run(AWS, "--version").startswith("aws-cli/2."))


def main():
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        os.umask(0o077)
        config = json.loads(CONFIG.read_text())
        preflight(config)
        bootstrap(config)
    except Exception:
        print("Worker bootstrap stopped", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
