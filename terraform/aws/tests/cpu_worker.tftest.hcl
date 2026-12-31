mock_provider "aws" {}

variables {
  account_id        = "579138739082"
  controller_ca_pem = "-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----"
}

run "disabled" {
  command = plan
  assert {
    condition     = length(aws_iam_role_policy.cpu_worker) == 0 && length(aws_iam_role_policy.controller) == 1
    error_message = "The existing read-only controller must remain unchanged by default."
  }
}

run "approved" {
  command = plan
  variables {
    cpu_worker = {
      run            = "cpu-20270101T000000Z-abcdef01"
      ami            = "ami-0123456789abcdef0"
      snapshot       = "snap-0123456789abcdef0"
      subnet         = "subnet-0123456789abcdef0"
      security_group = "sg-0123456789abcdef0"
    }
  }
  assert {
    condition = alltrue([for s in jsondecode(aws_iam_role_policy.cpu_worker["controller"].policy).Statement :
      s.Condition.DateGreaterThanEquals["aws:CurrentTime"] == "2027-01-01T00:00:00Z" &&
      s.Condition.DateLessThan["aws:CurrentTime"] == (contains(["TerminateWorker", "DeleteWorkerTemplate"], s.Sid) ? "2027-01-01T00:45:00Z" : "2027-01-01T00:10:00Z") &&
      s.Condition.StringEquals["aws:RequestedRegion"] == "ap-northeast-2" &&
      !contains(s.Resource, "*")
    ])
    error_message = "Every action must be scoped and expire at the correct deadline."
  }
  assert {
    condition = alltrue([for s in jsondecode(aws_iam_role_policy.cpu_worker["controller"].policy).Statement :
      s.Condition.StringEquals["ec2:InstanceType"] == "t3.small" &&
      s.Condition.StringEquals["ec2:InstanceProfile"] == "arn:aws:iam::579138739082:instance-profile/homelab-k3s-worker-bootstrap"
      if contains(s.Resource, "arn:aws:ec2:ap-northeast-2:579138739082:instance/*") && !contains(s.Action, "ec2:CreateTags")
    ])
    error_message = "Only the approved instance and profile are allowed."
  }
  assert {
    condition = alltrue([for s in jsondecode(aws_iam_role_policy.cpu_worker["controller"].policy).Statement :
      try(s.Condition.StringEquals["aws:RequestTag/HomelabRun"], s.Condition.StringEquals["aws:ResourceTag/HomelabRun"]) == var.cpu_worker.run &&
      try(s.Condition.StringEquals["aws:RequestTag/karpenter.sh/nodepool"], s.Condition.StringEquals["aws:ResourceTag/karpenter.sh/nodepool"]) == "homelab-cpu-poc"
      if !contains(["LaunchInputs", "PassWorkerRole"], s.Sid)
    ])
    error_message = "Require exact ownership and run identity."
  }
}

run "reject_alien_account" {
  command = plan
  variables {
    account_id = "012345678901"
    cpu_worker = {
      run            = "cpu-20270101T000000Z-abcdef01"
      ami            = "ami-0123456789abcdef0"
      snapshot       = "snap-0123456789abcdef0"
      subnet         = "subnet-0123456789abcdef0"
      security_group = "sg-0123456789abcdef0"
    }
  }
  expect_failures = [var.cpu_worker]
}

run "reject_template_values" {
  command = plan
  variables {
    cpu_worker = {
      run            = "cpu-20270101T000000Z-abcdef01"
      ami            = "ami-00000000000000000"
      snapshot       = "snap-0123456789abcdef0"
      subnet         = "subnet-0123456789abcdef0"
      security_group = "sg-0123456789abcdef0"
    }
  }
  expect_failures = [var.cpu_worker]
}
