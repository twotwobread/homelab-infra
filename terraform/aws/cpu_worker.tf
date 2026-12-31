# Optional, additive policy for a single, externally guarded Karpenter run.
# Derive deadlines from the immutable run ID, never from plan/apply time.
variable "cpu_worker" {
  type = object({
    run            = string
    ami            = string
    snapshot       = string
    subnet         = string
    security_group = string
  })
  default = null
  validation {
    condition = var.cpu_worker == null ? true : (
      var.account_id == "579138739082" && var.controller_ca_pem != null &&
      can(timeadd(format("%s-%s-%sT%s:%s:%sZ", regex("^cpu-([0-9]{4})([0-9]{2})([0-9]{2})T([0-9]{2})([0-9]{2})([0-9]{2})Z-[a-f0-9]{8}$", var.cpu_worker.run)...), "0s")) &&
      alltrue([for prefix, id in {
        ami    = var.cpu_worker.ami
        snap   = var.cpu_worker.snapshot
        subnet = var.cpu_worker.subnet
        sg     = var.cpu_worker.security_group
      } : can(regex("^${prefix}-[a-f0-9]{17}$", id)) && id != "${prefix}-00000000000000000"])
    )
    error_message = "Require the homelab controller, UTC cpu-YYYYMMDDTHHMMSSZ-8hex run and reviewed non-placeholder launch IDs."
  }
}

locals {
  worker_start = try(format("%s-%s-%sT%s:%s:%sZ", regex("^cpu-([0-9]{4})([0-9]{2})([0-9]{2})T([0-9]{2})([0-9]{2})([0-9]{2})Z-[a-f0-9]{8}$", var.cpu_worker.run)...), null)
  worker_arn   = "arn:aws:ec2:ap-northeast-2:${var.account_id}"
  worker_role  = "homelab-k3s-worker-bootstrap"
  worker_tags = {
    HomelabRun                       = try(var.cpu_worker.run, null)
    HomelabExperiment                = "karpenter-single-cpu"
    "kubernetes.io/cluster/homelab"  = "owned"
    "eks:eks-cluster-name"           = "homelab"
    HomelabPool                      = "homelab-cpu-poc"
    "karpenter.sh/nodepool"          = ["homelab-cpu-poc", ""]
    "karpenter.k8s.aws/ec2nodeclass" = "homelab-cpu-poc"
  }
  worker_requested = { for k, v in local.worker_tags : "aws:RequestTag/${k}" => v }
  worker_owned     = { for k, v in local.worker_tags : "aws:ResourceTag/${k}" => v }
  worker_instance = {
    "ec2:InstanceType"    = "t3.small"
    "ec2:InstanceProfile" = "arn:aws:iam::${var.account_id}:instance-profile/${local.worker_role}"
  }
  worker_launch    = ["ec2:RunInstances", "ec2:CreateFleet"]
  worker_resources = [for r in ["fleet", "volume", "network-interface"] : "${local.worker_arn}:${r}/*"]
  worker_template  = "${local.worker_arn}:launch-template/*"
  worker_vm        = "${local.worker_arn}:instance/*"
}

# v1.15.5 upstream validation constructs an unlabeled synthetic NodeClaim.
# Its launch template may be reused. StringEquals requires a present pool tag
# even for the empty alternative. HomelabPool stays mandatory on real calls too.
# This cannot distinguish a synthetic claim from a real empty-label request.
resource "aws_iam_role_policy" "cpu_worker" {
  for_each = var.cpu_worker == null ? {} : local.controller
  role     = aws_iam_role.controller[each.key].name
  name     = "controller-cpu-trial"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [for rule in [
      {
        sid     = "LaunchInputs"
        actions = local.worker_launch
        resources = [
          "arn:aws:ec2:ap-northeast-2::image/${var.cpu_worker.ami}",
          "arn:aws:ec2:ap-northeast-2::snapshot/${var.cpu_worker.snapshot}",
          "${local.worker_arn}:subnet/${var.cpu_worker.subnet}",
          "${local.worker_arn}:security-group/${var.cpu_worker.security_group}"
        ]
        equals = {}
      },
      {
        sid       = "PassWorkerRole"
        actions   = ["iam:PassRole"]
        resources = ["arn:aws:iam::${var.account_id}:role/${local.worker_role}"]
        equals    = { "iam:PassedToService" = "ec2.amazonaws.com" }
      },
      {
        sid       = "CreateWorkerTemplate"
        actions   = ["ec2:CreateLaunchTemplate"]
        resources = [local.worker_template]
        equals    = local.worker_requested
      },
      {
        sid       = "UseWorkerTemplate"
        actions   = local.worker_launch
        resources = [local.worker_template]
        equals    = local.worker_owned
      },
      {
        # CreateFleet checks may omit launch-template attributes. The
        # corresponding RunInstances permission still requires both values.
        sid       = "FleetWorker"
        actions   = ["ec2:CreateFleet"]
        resources = [local.worker_vm]
        equals    = local.worker_requested
        extra     = { StringEqualsIfExists = local.worker_instance }
      },
      {
        sid       = "LaunchWorker"
        actions   = ["ec2:RunInstances"]
        resources = [local.worker_vm]
        equals    = merge(local.worker_requested, local.worker_instance)
      },
      {
        sid       = "LaunchDependencies"
        actions   = local.worker_launch
        resources = local.worker_resources
        equals    = local.worker_requested
      },
      {
        sid       = "TagOnCreate"
        actions   = ["ec2:CreateTags"]
        resources = concat(local.worker_resources, [local.worker_template, local.worker_vm])
        equals    = merge(local.worker_requested, { "ec2:CreateAction" = ["RunInstances", "CreateFleet", "CreateLaunchTemplate"] })
      },
      {
        sid       = "TagNodeClaim"
        actions   = ["ec2:CreateTags"]
        resources = [local.worker_vm]
        equals    = local.worker_owned
        extra     = { "ForAllValues:StringEquals" = { "aws:TagKeys" = ["Name", "karpenter.sh/nodeclaim"] } }
      },
      {
        sid       = "TerminateWorker"
        actions   = ["ec2:TerminateInstances"]
        resources = [local.worker_vm]
        equals    = local.worker_owned
        extra     = { StringEqualsIfExists = local.worker_instance }
        cleanup   = true
      },
      {
        sid       = "DeleteWorkerTemplate"
        actions   = ["ec2:DeleteLaunchTemplate"]
        resources = [local.worker_template]
        equals    = local.worker_owned
        cleanup   = true
      }
      ] : {
      Effect   = "Allow"
      Sid      = rule.sid
      Action   = rule.actions
      Resource = rule.resources
      Condition = merge({
        StringEquals          = merge(rule.equals, { "aws:RequestedRegion" = "ap-northeast-2" })
        DateGreaterThanEquals = { "aws:CurrentTime" = local.worker_start }
        DateLessThan          = { "aws:CurrentTime" = timeadd(local.worker_start, try(rule.cleanup, false) ? "45m" : "10m") }
      }, try(rule.extra, {}))
    }]
  })
}
