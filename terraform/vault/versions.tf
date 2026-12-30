terraform {
  required_version = "~> 1.14.0"
  required_providers {
    vault = {
      source  = "hashicorp/vault"
      version = "~> 5.0"
    }
  }
}

variable "vault_address" {
  description = "Private Vault HTTPS endpoint without credentials or path."
  type        = string
  nullable    = false
  validation {
    condition     = can(regex("^https://[a-zA-Z0-9.-]+(:[0-9]{1,5})?/?$", var.vault_address))
    error_message = "Supply an HTTPS hostname with an optional port."
  }
}

provider "vault" {
  address         = var.vault_address
  skip_tls_verify = false
}
