variable "project_id" {
  description = "Target Google Cloud project ID for TrailForge Offroad Planner."
  type        = string
}

variable "region" {
  description = "Primary GCP region for Cloud Run, Vertex AI, Cloud SQL, and Artifact Registry."
  type        = string
  default     = "us-central1"
}

variable "environment" {
  description = "Deployment environment label (staging or production)."
  type        = string
  default     = "staging"

  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment must be either 'staging' or 'production'."
  }
}

variable "container_image" {
  description = "Full Artifact Registry container image URI for the TrailForge ADK service."
  type        = string
}

variable "cloud_sql_tier" {
  description = "Cloud SQL PostgreSQL machine tier for ADK DatabaseSessionService."
  type        = string
  default     = "db-f1-micro"
}

variable "enable_cloud_dlp" {
  description = "Enable Google Cloud Sensitive Data Protection (Cloud DLP) PII scrubbing at runtime."
  type        = bool
  default     = true
}

variable "model_armor_template_id" {
  description = "Optional Google Cloud Model Armor template resource name for prompt/response screening."
  type        = string
  default     = ""
}
