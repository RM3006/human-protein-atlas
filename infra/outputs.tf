output "bucket_name" {
  value       = aws_s3_bucket.atlas_raw.id
  description = "Name of the provisioned R2 raw-data bucket."
}

output "r2_s3_endpoint" {
  value       = "https://${var.cloudflare_account_id}.r2.cloudflarestorage.com"
  description = "S3-compatible endpoint for the R2 account."
}

output "bronze_iceberg_bucket_name" {
  value       = cloudflare_r2_bucket.atlas_bronze_iceberg.name
  description = "Name of the provisioned v2 Bronze Iceberg bucket."
}

output "bronze_iceberg_catalog_name" {
  value       = cloudflare_r2_data_catalog.atlas_bronze_iceberg.name
  description = "Basin Catalog / R2 Data Catalog warehouse name for Bronze Iceberg."
}

output "bronze_iceberg_catalog_status" {
  value       = cloudflare_r2_data_catalog.atlas_bronze_iceberg.status
  description = "Activation status of the Bronze Iceberg catalog."
}

output "serving_bucket_name" {
  value       = cloudflare_r2_bucket.atlas_serving.name
  description = "Name of the provisioned v2 Gold Parquet serving bucket."
}
