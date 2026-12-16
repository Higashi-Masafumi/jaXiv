variable "project_id" {
  description = "GCP Project ID"
  type        = string
}

variable "region" {
  description = "GCP region for resources"
  type        = string
  default     = "asia-northeast1"
}

variable "app_name" {
  description = "Application name"
  type        = string
  default     = "jaxiv"
}

variable "environment" {
  description = "Environment (dev, staging, prod)"
  type        = string
  default     = "dev"
}

variable "backend_image" {
  description = "Backend image URI for the initial Cloud Run service creation"
  type        = string
}

variable "backend_public" {
  description = "Allow public Cloud Run invocation after the private service has been verified"
  type        = bool
  default     = false
}

variable "backend_auto_deploy" {
  description = "Deploy backend changes on main using the connected GitHub repository"
  type        = bool
  default     = false
}

variable "backend_secret_versions" {
  description = "Secret Manager version overrides by environment variable name"
  type        = map(string)
  default     = {}
}

# The generation kinds each service handles, passed as GENERATION_ENABLED_KINDS (a JSON array).
# Enable a kind on the worker before the API accepts it, and stop the API before the worker
# (see README.md): a job the worker has no handler for fails.
variable "worker_generation_kinds" {
  description = "Generation kinds jaxiv-worker processes (\"translation\", \"blog\")"
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for kind in var.worker_generation_kinds : contains(["translation", "blog"], kind)])
    error_message = "worker_generation_kinds may only contain \"translation\" and \"blog\"."
  }
}

variable "api_generation_kinds" {
  description = "Generation kinds jaxiv-backend accepts; each must already be in worker_generation_kinds"
  type        = list(string)
  default     = []

  validation {
    condition     = alltrue([for kind in var.api_generation_kinds : contains(var.worker_generation_kinds, kind)])
    error_message = "The API may only accept kinds the worker already processes: add them to worker_generation_kinds first."
  }
}
