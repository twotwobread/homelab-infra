#!/usr/bin/env python3
"""Render ONLY non-secret K3s agent settings; not a runnable join configuration."""
import argparse
import ipaddress
import re
from urllib.parse import urlparse

import yaml


def agent_config(instance_id, zone, node_ip, endpoint):
    if not re.fullmatch(r"i-[0-9a-f]{17}", instance_id):
        raise ValueError("invalid instance ID")
    if not re.fullmatch(r"ap-northeast-2[a-d]", zone):
        raise ValueError("expected Seoul availability zone")
    if ipaddress.ip_address(node_ip) not in ipaddress.ip_network("100.64.0.0/10"):
        raise ValueError("expected Tailscale IPv4")
    url = urlparse(endpoint)
    if (url.scheme != "https" or not url.hostname or url.username or url.password
            or url.query or url.fragment or url.path not in ("", "/")
            or url.port != 6443):
        raise ValueError("expected credential-free HTTPS K3s endpoint on 6443")
    return {
        "server": endpoint,
        "node-name": instance_id,
        "node-ip": node_ip,
        "flannel-iface": "tailscale0",
        "node-taint": ["karpenter.sh/unregistered:NoExecute"],
        "kubelet-arg": [f"provider-id=aws:///{zone}/{instance_id}", "max-pods=110"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance-id", required=True)
    parser.add_argument("--zone", required=True)
    parser.add_argument("--node-ip", required=True)
    parser.add_argument("--endpoint", required=True)
    args = parser.parse_args()
    try:
        config = agent_config(args.instance_id, args.zone, args.node_ip, args.endpoint)
    except ValueError:
        parser.exit(2, "invalid non-secret bootstrap metadata\n")
    print(yaml.safe_dump(config, sort_keys=False), end="")
