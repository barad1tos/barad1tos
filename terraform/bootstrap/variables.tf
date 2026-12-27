variable "account_id" {
  description = "Cloudflare account that owns both state buckets and the Worker."
  type        = string

  validation {
    condition     = can(regex("^[a-f0-9]{32}$", var.account_id))
    error_message = "Use a 32-character Cloudflare account ID in lowercase hexadecimal."
  }

  nullable = false
}

variable "bucket_name" {
  description = "Original R2 bucket holding the bootstrap state."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$", var.bucket_name))
    error_message = "Use a 3–63 character R2 bucket name with lowercase letters, digits and interior hyphens."
  }

  nullable = false
}

variable "worker_bucket_name" {
  description = "Separate R2 bucket for the Worker state."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$", var.worker_bucket_name)) && var.worker_bucket_name != var.bucket_name
    error_message = "Choose a valid Worker bucket distinct from the bootstrap bucket."
  }

  nullable = false
}

variable "worker_id" {
  description = "Immutable ID of the existing profile-lastfm Worker."
  type        = string

  validation {
    condition     = can(regex("^[a-f0-9]{32}$", var.worker_id))
    error_message = "Use the 32-character lowercase hexadecimal Worker ID."
  }

  nullable = false
}

variable "budget_email" {
  description = "Existing email recipient for the account usage alert."
  type        = string
  sensitive   = true

  validation {
    condition     = trimspace(var.budget_email) != ""
    error_message = "Provide the current recipient of the USD 5 alert."
  }

  nullable = false
}
