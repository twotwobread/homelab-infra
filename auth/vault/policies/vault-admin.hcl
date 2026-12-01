# Vault ACL: vault-admin
# Scope: the homelab K3s worker bootstrap setup, not all Vault administration.
path "sys/auth" {
  capabilities = ["read"]
}

path "sys/mounts" {
  capabilities = ["read"]
}

path "sys/auth/worker-kubernetes" {
  capabilities = ["create", "update", "sudo"]
}

path "sys/auth/worker-aws" {
  capabilities = ["create", "update", "sudo"]
}

path "sys/mounts/worker-bootstrap" {
  capabilities = ["create", "update"]
}

path "sys/policies/acl/tailscale-key-issuer" {
  capabilities = ["create", "read", "update"]
}

path "sys/policies/acl/k3s-worker-bootstrap" {
  capabilities = ["create", "read", "update"]
}

path "auth/worker-kubernetes/config" {
  capabilities = ["create", "read", "update"]
}

path "auth/worker-kubernetes/role/tailscale-key-issuer" {
  capabilities = ["create", "read", "update"]
}

path "auth/worker-aws/config/client" {
  capabilities = ["create", "read", "update"]
}

path "auth/worker-aws/role/k3s-worker-bootstrap" {
  capabilities = ["create", "read", "update"]
}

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
