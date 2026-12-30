output "cloud_run_service_url" {
  description = "HTTPS endpoint of the deployed TrailForge ADK Cloud Run service."
  value       = google_cloud_run_v2_service.trailforge_agent.uri
}

output "runtime_service_account_email" {
  description = "Least-privilege service account email attached to the agent runtime."
  value       = google_service_account.agent_runtime.email
}

output "cloud_sql_connection_name" {
  description = "Cloud SQL PostgreSQL connection name for ADK DatabaseSessionService."
  value       = google_sql_database_instance.sessions.connection_name
}

output "agent_engine_staging_bucket" {
  description = "GCS bucket URI for `adk deploy agent_engine` deployments."
  value       = google_storage_bucket.agent_engine_staging.url
}

output "artifact_registry_repository" {
  description = "Artifact Registry repository name for container builds."
  value       = google_artifact_registry_repository.trailforge.name
}
