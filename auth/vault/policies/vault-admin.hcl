# Vault ACL: vault-admin
# Scope: register, rotate, and publish the two worker-bootstrap KV values.
# Provisioning mounts and auth methods is outside this policy.

path "worker-bootstrap/metadata/k3s-agent-token" {
  capabilities = ["read"]
}

path "worker-bootstrap/metadata/tailscale-oauth-client" {
  capabilities = ["read"]
}

# Only these source values can be read for Vault → Secrets Manager publishing.
path "worker-bootstrap/data/k3s-agent-token" {
  capabilities = ["create", "read", "update"]
}

path "worker-bootstrap/data/tailscale-oauth-client" {
  capabilities = ["create", "read", "update"]
}
