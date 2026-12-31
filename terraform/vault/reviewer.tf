# The reviewer may refresh only its own JWT, keeping API origin and CA fixed.
variable "reviewer_ca" {
  type    = string
  default = null
  validation {
    condition     = var.reviewer_ca == null ? true : can(regex("^-----BEGIN CERTIFICATE-----[A-Za-z0-9+/=\\r\\n]+-----END CERTIFICATE-----$", trimspace(var.reviewer_ca)))
    error_message = "Expected the public K3s CA PEM."
  }
}

resource "vault_policy" "reviewer" {
  count  = var.reviewer_ca == null ? 0 : 1
  name   = "karpenter-controller-reviewer"
  policy = <<-EOT
    path "auth/${vault_auth_backend.controller.path}/config" {
      capabilities = ["update"]
      required_parameters = ["kubernetes_host", "kubernetes_ca_cert", "disable_local_ca_jwt", "token_reviewer_jwt"]
      allowed_parameters = {
        "kubernetes_host" = ["https://172.30.1.70:6443"]
        "kubernetes_ca_cert" = [${jsonencode("${trimspace(var.reviewer_ca)}\n")}]
        "disable_local_ca_jwt" = [true]
        "token_reviewer_jwt" = []
      }
    }
  EOT
  lifecycle { prevent_destroy = true }
}

resource "vault_kubernetes_auth_backend_role" "reviewer" {
  count                            = var.reviewer_ca == null ? 0 : 1
  backend                          = vault_auth_backend.controller.path
  role_name                        = "refresh-reviewer"
  bound_service_account_names      = ["karpenter-controller-reviewer"]
  bound_service_account_namespaces = ["cert-manager"]
  audience                         = "vault://karpenter/reviewer"
  token_policies                   = [vault_policy.reviewer[0].name]
  token_no_default_policy          = true
  token_ttl                        = 60
  token_max_ttl                    = 60
  token_num_uses                   = 1
}
