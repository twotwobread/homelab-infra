# Isolated test mounts. CA creation and TokenReview configuration are separate
# operations. Never place a reviewer JWT or CA private key in Terraform state.
resource "vault_mount" "test" {
  path                      = "karpenter-phase2-pki"
  type                      = "pki"
  default_lease_ttl_seconds = 3600
  max_lease_ttl_seconds     = 2592000
  lifecycle {
    prevent_destroy = true
  }
}

resource "vault_pki_secret_backend_role" "test" {
  backend                     = vault_mount.test.path
  name                        = "controller-test"
  allowed_domains             = ["karpenter-controller.phase2.internal"]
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
  ttl                         = "3600"
  max_ttl                     = "3600"
}

resource "vault_policy" "test" {
  name   = "karpenter-phase2"
  policy = <<-EOT
    path "${vault_mount.test.path}/sign/${vault_pki_secret_backend_role.test.name}" {
      capabilities = ["update"]
    }
  EOT
}

resource "vault_auth_backend" "test" {
  type = "kubernetes"
  path = "karpenter-phase2-kubernetes"
}

resource "vault_kubernetes_auth_backend_role" "test" {
  backend                          = vault_auth_backend.test.path
  role_name                        = "controller-test"
  bound_service_account_names      = ["karpenter-phase2-issuer"]
  bound_service_account_namespaces = ["karpenter"]
  audience                         = "vault://karpenter/karpenter-phase2"
  token_policies                   = [vault_policy.test.name]
  token_no_default_policy          = true
  token_ttl                        = 60
  token_max_ttl                    = 60
}
