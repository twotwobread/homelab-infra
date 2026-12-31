mock_provider "aws" {}
variables {
  account_id = "012345678901"
}
run "no_key_input" {
  command = plan
  variables {
    test_ca_pem = "-----BEGIN PRIVATE KEY-----\nREJECT\n-----END PRIVATE KEY-----"
  }
  expect_failures = [var.test_ca_pem]
}

run "limited_test_session" {
  command = plan
  variables {
    test_ca_pem = "-----BEGIN CERTIFICATE-----\nVEVTVA==\n-----END CERTIFICATE-----"
  }
  assert {
    condition = (
      aws_rolesanywhere_profile.test["phase2"].duration_seconds == 900 &&
      one(jsondecode(aws_iam_role_policy.test["phase2"].policy).Statement[0].Action) == "ec2:DescribeAvailabilityZones" &&
      jsondecode(aws_iam_role_policy.test["phase2"].policy).Statement[0].Condition.StringEquals["aws:RequestedRegion"] == "ap-northeast-2"
    )
    error_message = "Test profile must be limited to Seoul zone discovery."
  }
}

run "controller_readonly" {
  command = plan
  variables {
    controller_ca_pem = "-----BEGIN CERTIFICATE-----\nVEVTVA==\n-----END CERTIFICATE-----"
  }
  assert {
    condition = (
      aws_rolesanywhere_profile.controller["controller"].duration_seconds == 900 &&
      alltrue([for action in flatten(jsondecode(aws_iam_role_policy.controller["controller"].policy).Statement[*].Action) :
      startswith(action, "ec2:Describe") || action == "pricing:GetProducts"]) &&
      length(aws_rolesanywhere_profile.controller) == 1 &&
      length(aws_rolesanywhere_profile.test) == 0
    )
    error_message = "Controller must be independent of the test role and read only."
  }
}
