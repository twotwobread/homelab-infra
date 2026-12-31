# Dedicated controller mounts. CA creation and TokenReview configuration are separate
# operations. Never place a reviewer JWT or CA private key in Terraform state.
resource "vault_mount" "controller" {
  path                      = "karpenter-controller-pki"
  type                      = "pki"
  default_lease_ttl_seconds = 86400
  max_lease_ttl_seconds     = 31536000
  lifecycle {
    prevent_destroy = true
  }
}

resource "vault_pki_secret_backend_role" "controller" {
  backend                     = vault_mount.controller.path
  name                        = "controller"
  allowed_domains             = ["karpenter-controller.homelab.internal"]
  allow_bare_domains          = true
  allow_any_name              = false
  allow_subdomains            = false
  allow_glob_domains          = false
  allow_wildcard_certificates = false
  allow_ip_sans               = false
  allow_localhost             = false
  enforce_hostnames           = true
  require_cn                  = true
  use_csr_common_name         = true
  use_csr_sans                = true
  key_type                    = "rsa"
  key_bits                    = 2048
  key_usage                   = ["DigitalSignature"]
  client_flag                 = true
  server_flag                 = false
  code_signing_flag           = false
  email_protection_flag       = false
  ttl                         = "86400"
  max_ttl                     = "86400"
}

resource "vault_policy" "controller" {
  name   = "karpenter-controller"
  policy = <<-EOT
    path "${vault_mount.controller.path}/sign/${vault_pki_secret_backend_role.controller.name}" {
      capabilities = ["update"]
    }
  EOT
}

resource "vault_auth_backend" "controller" {
  type = "kubernetes"
  path = "karpenter-controller-kubernetes"
}

resource "vault_kubernetes_auth_backend_role" "controller" {
  backend                          = vault_auth_backend.controller.path
  role_name                        = "controller"
  bound_service_account_names      = ["karpenter-controller-issuer"]
  bound_service_account_namespaces = ["karpenter"]
  audience                         = "vault://karpenter/karpenter-controller"
  token_policies                   = [vault_policy.controller.name]
  token_no_default_policy          = true
  token_ttl                        = 60
  token_max_ttl                    = 60
}
