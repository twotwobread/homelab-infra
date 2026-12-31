variable "controller_ca_pem" {
  type    = string
  default = null
  validation {
    condition     = var.controller_ca_pem == null ? true : can(regex("^-----BEGIN CERTIFICATE-----[A-Za-z0-9+/=\\r\\n]+-----END CERTIFICATE-----$", trimspace(var.controller_ca_pem)))
    error_message = "A single public controller CA is required."
  }
}

locals {
  controller = var.controller_ca_pem == null ? {} : { controller = "homelab-karpenter-controller" }
}

resource "aws_rolesanywhere_trust_anchor" "controller" {
  for_each = local.controller
  name     = each.value
  enabled  = true
  lifecycle { prevent_destroy = true }
  source {
    source_type = "CERTIFICATE_BUNDLE"
    source_data {
      x509_certificate_data = "${trimspace(var.controller_ca_pem)}\n"
    }
  }
}

resource "aws_iam_role" "controller" {
  for_each = local.controller
  name     = each.value
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "rolesanywhere.amazonaws.com" }
      Action    = ["sts:AssumeRole", "sts:TagSession", "sts:SetSourceIdentity"]
      Condition = {
        ArnEquals = { "aws:SourceArn" = aws_rolesanywhere_trust_anchor.controller[each.key].arn }
        StringEquals = {
          "aws:SourceAccount"               = var.account_id
          "aws:PrincipalTag/x509Issuer/CN"  = "karpenter-controller-ca"
          "aws:PrincipalTag/x509Subject/CN" = "karpenter-controller.homelab.internal"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "controller" {
  for_each = local.controller
  name     = "controller-read-only"
  role     = aws_iam_role.controller[each.key].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "ec2:DescribeAvailabilityZones", "ec2:DescribeCapacityReservations",
        "ec2:DescribeImages", "ec2:DescribeInstances", "ec2:DescribeInstanceStatus",
        "ec2:DescribeInstanceTypeOfferings", "ec2:DescribeInstanceTypes",
        "ec2:DescribeLaunchTemplates", "ec2:DescribePlacementGroups",
        "ec2:DescribeSecurityGroups", "ec2:DescribeSpotPriceHistory", "ec2:DescribeSubnets"
      ]
      Resource  = "*"
      Condition = { StringEquals = { "aws:RequestedRegion" = "ap-northeast-2" } }
      }, {
      Effect   = "Allow"
      Action   = ["pricing:GetProducts"]
      Resource = "*"
    }]
  })
}

resource "aws_rolesanywhere_profile" "controller" {
  for_each         = local.controller
  name             = each.value
  enabled          = true
  role_arns        = [aws_iam_role.controller[each.key].arn]
  duration_seconds = 900
  depends_on       = [aws_iam_role_policy.controller]
}
