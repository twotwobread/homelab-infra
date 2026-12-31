terraform {
  backend "local" {}
}

variable "test_ca_pem" {
  type    = string
  default = null
  validation {
    condition     = var.test_ca_pem == null ? true : can(regex("^-----BEGIN CERTIFICATE-----[A-Za-z0-9+/=\\r\\n]+-----END CERTIFICATE-----$", trimspace(var.test_ca_pem)))
    error_message = "A single public test CA is required."
  }
}

locals {
  test = var.test_ca_pem == null ? {} : { phase2 = "homelab-karpenter-phase2" }
}

resource "aws_rolesanywhere_trust_anchor" "test" {
  for_each = local.test
  name     = each.value
  enabled  = true
  source {
    source_type = "CERTIFICATE_BUNDLE"
    source_data {
      x509_certificate_data = "${trimspace(var.test_ca_pem)}\n"
    }
  }
}

resource "aws_iam_role" "test" {
  for_each = local.test
  name     = each.value
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "rolesanywhere.amazonaws.com" }
      Action    = ["sts:AssumeRole", "sts:TagSession", "sts:SetSourceIdentity"]
      Condition = {
        ArnEquals = { "aws:SourceArn" = aws_rolesanywhere_trust_anchor.test[each.key].arn }
        StringEquals = {
          "aws:SourceAccount"               = var.account_id
          "aws:PrincipalTag/x509Issuer/CN"  = "karpenter-phase2-test-ca"
          "aws:PrincipalTag/x509Subject/CN" = "karpenter-controller.phase2.internal"
        }
      }
    }]
  })
}

resource "aws_iam_role_policy" "test" {
  for_each = local.test
  name     = "read-zones"
  role     = aws_iam_role.test[each.key].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = ["ec2:DescribeAvailabilityZones"]
      Resource  = "*"
      Condition = { StringEquals = { "aws:RequestedRegion" = "ap-northeast-2" } }
    }]
  })
}

resource "aws_rolesanywhere_profile" "test" {
  for_each         = local.test
  name             = each.value
  enabled          = true
  role_arns        = [aws_iam_role.test[each.key].arn]
  duration_seconds = 900
  depends_on       = [aws_iam_role_policy.test]
}
