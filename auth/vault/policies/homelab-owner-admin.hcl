# Attach only to the verified homelab-owner OIDC entity.
# Never attach to the controller, a workload, or a shared role.
path "*" {
  capabilities = ["create", "read", "update", "patch", "delete", "list", "sudo", "subscribe"]
}

# Match the existing exact ACL paths, which take precedence over the wildcard.
path "worker-bootstrap/metadata/k3s-agent-token" {
  capabilities = ["create", "read", "update", "patch", "delete", "list", "sudo", "subscribe"]
}

path "worker-bootstrap/metadata/tailscale-oauth-client" {
  capabilities = ["create", "read", "update", "patch", "delete", "list", "sudo", "subscribe"]
}

path "worker-bootstrap/data/k3s-agent-token" {
  capabilities = ["create", "read", "update", "patch", "delete", "list", "sudo", "subscribe"]
}

path "worker-bootstrap/data/tailscale-oauth-client" {
  capabilities = ["create", "read", "update", "patch", "delete", "list", "sudo", "subscribe"]
}

path "kv/data/learning/demo" {
  capabilities = ["create", "read", "update", "patch", "delete", "list", "sudo", "subscribe"]
}
