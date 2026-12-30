mock_provider "vault" {}

run "accept_https" {
  command = plan
  variables {
    vault_address = "https://vault.example.invalid:8200"
  }
}

run "reject_plaintext" {
  command = plan
  variables {
    vault_address = "http://vault.example.invalid"
  }
  expect_failures = [var.vault_address]
}

run "reject_userinfo" {
  command = plan
  variables {
    vault_address = "https://user@vault.example.invalid"
  }
  expect_failures = [var.vault_address]
}
