mock_provider "vault" {}
variables {
  vault_address = "https://vault.example.invalid"
}
run "test_identity" {
  command = plan
  assert {
    condition = (
      vault_pki_secret_backend_role.test.allowed_domains == tolist(["karpenter-controller.phase2.internal"]) &&
      !vault_pki_secret_backend_role.test.allow_subdomains &&
      !vault_pki_secret_backend_role.test.allow_wildcard_certificates &&
      !vault_pki_secret_backend_role.test.allow_ip_sans &&
      !vault_pki_secret_backend_role.test.server_flag &&
      vault_pki_secret_backend_role.test.max_ttl == "3600"
    )
    error_message = "Test certificate identity or validity broadened."
  }
  assert {
    condition = (
      one(vault_kubernetes_auth_backend_role.test.bound_service_account_names) == "karpenter-phase2-issuer" &&
      one(vault_kubernetes_auth_backend_role.test.bound_service_account_namespaces) == "karpenter" &&
      vault_kubernetes_auth_backend_role.test.audience == "vault://karpenter/karpenter-phase2" &&
      vault_kubernetes_auth_backend_role.test.token_no_default_policy &&
      one(vault_kubernetes_auth_backend_role.test.token_policies) == "karpenter-phase2" &&
      trimspace(vault_policy.test.policy) == "path \"karpenter-phase2-pki/sign/controller-test\" {\n  capabilities = [\"update\"]\n}"
    )
    error_message = "Only the test issuer may access the scoped signing path."
  }
}

run "controller_isolation" {
  command = plan
  variables {
    vault_address = "https://vault.example.invalid"
    reviewer_ca   = "-----BEGIN CERTIFICATE-----\nVEVTVA==\n-----END CERTIFICATE-----"
  }
  assert {
    condition = (
      vault_mount.controller.max_lease_ttl_seconds == 31536000 &&
      vault_pki_secret_backend_role.controller.max_ttl == "86400" &&
      one(vault_pki_secret_backend_role.controller.allowed_domains) == "karpenter-controller.homelab.internal" &&
      !vault_pki_secret_backend_role.controller.allow_subdomains &&
      !vault_pki_secret_backend_role.controller.allow_wildcard_certificates &&
      !vault_pki_secret_backend_role.controller.server_flag &&
      one(vault_kubernetes_auth_backend_role.controller.bound_service_account_names) == "karpenter-controller-issuer" &&
      vault_kubernetes_auth_backend_role.controller.audience == "vault://karpenter/karpenter-controller"
    )
    error_message = "Controller identity or TTL mismatch."
  }
  assert {
    condition = (
      vault_kubernetes_auth_backend_role.reviewer[0].token_num_uses == 1 &&
      one(vault_kubernetes_auth_backend_role.reviewer[0].bound_service_account_namespaces) == "cert-manager" &&
      one(vault_kubernetes_auth_backend_role.reviewer[0].token_policies) == "karpenter-controller-reviewer" &&
      strcontains(vault_policy.reviewer[0].policy, "allowed_parameters") &&
      !strcontains(vault_policy.reviewer[0].policy, "sign/")
    )
    error_message = "Reviewer must not sign certificates."
  }
}
