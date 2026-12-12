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
