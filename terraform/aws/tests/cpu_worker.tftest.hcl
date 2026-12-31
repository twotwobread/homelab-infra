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
      length(s.Action) == 1 &&
      (s.Action[0] == "ec2:RunInstances" ? (
        s.Condition.StringEquals["ec2:InstanceType"] == "t3.small" &&
        s.Condition.StringEquals["ec2:InstanceProfile"] == "arn:aws:iam::579138739082:instance-profile/homelab-k3s-worker-bootstrap"
        ) : (
        contains(["ec2:CreateFleet", "ec2:TerminateInstances"], s.Action[0]) &&
        s.Condition.StringEqualsIfExists["ec2:InstanceType"] == "t3.small" &&
        s.Condition.StringEqualsIfExists["ec2:InstanceProfile"] == "arn:aws:iam::579138739082:instance-profile/homelab-k3s-worker-bootstrap" &&
        !can(s.Condition.StringEquals["ec2:InstanceType"]) && !can(s.Condition.StringEquals["ec2:InstanceProfile"])
      ))
      if contains(s.Resource, "arn:aws:ec2:ap-northeast-2:579138739082:instance/*") && !contains(s.Action, "ec2:CreateTags")
    ])
    error_message = "Require both attributes on RunInstances and enforce supplied values for fleet and termination."
  }
  assert {
    condition = toset(flatten([for s in jsondecode(aws_iam_role_policy.cpu_worker["controller"].policy).Statement : s.Action
      if contains(s.Resource, "arn:aws:ec2:ap-northeast-2:579138739082:instance/*") && !contains(s.Action, "ec2:CreateTags")
    ])) == toset(["ec2:RunInstances", "ec2:CreateFleet", "ec2:TerminateInstances"])
    error_message = "All three instance actions must be present."
  }
  assert {
    condition = alltrue([for s in jsondecode(aws_iam_role_policy.cpu_worker["controller"].policy).Statement :
      try(s.Condition.StringEquals["aws:RequestTag/HomelabRun"], s.Condition.StringEquals["aws:ResourceTag/HomelabRun"]) == var.cpu_worker.run &&
      try(s.Condition.StringEquals["aws:RequestTag/HomelabPool"], s.Condition.StringEquals["aws:ResourceTag/HomelabPool"]) == "homelab-cpu-poc" &&
      try(s.Condition.StringEquals["aws:RequestTag/HomelabExperiment"], s.Condition.StringEquals["aws:ResourceTag/HomelabExperiment"]) == "karpenter-single-cpu" &&
      try(s.Condition.StringEquals["aws:RequestTag/kubernetes.io/cluster/homelab"], s.Condition.StringEquals["aws:ResourceTag/kubernetes.io/cluster/homelab"]) == "owned" &&
      try(s.Condition.StringEquals["aws:RequestTag/karpenter.k8s.aws/ec2nodeclass"], s.Condition.StringEquals["aws:ResourceTag/karpenter.k8s.aws/ec2nodeclass"]) == "homelab-cpu-poc" &&
      toset(try(s.Condition.StringEquals["aws:RequestTag/karpenter.sh/nodepool"], s.Condition.StringEquals["aws:ResourceTag/karpenter.sh/nodepool"])) == toset(["homelab-cpu-poc", ""])
      if !contains(["LaunchInputs", "PassWorkerRole"], s.Sid)
    ])
    error_message = "Enforce a fixed trial pool. Require the Karpenter pool tag even when the synthetic value is empty."
  }
  assert {
    condition     = length(aws_iam_role_policy.cpu_worker["controller"].policy) + length(aws_iam_role_policy.controller["controller"].policy) <= 10240
    error_message = "All managed inline policies together must fit the IAM role limit."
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
