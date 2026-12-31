mock_provider "aws" {}

run "accept_account" {
  command = plan
  variables {
    account_id = "012345678901"
  }
}

run "reject_account_alias" {
  command = plan
  variables {
    account_id = "homelab"
  }
  expect_failures = [var.account_id]
}
