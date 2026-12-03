variable "cloudflare_account_id" {
  type        = string
  description = "Cloudflare account id; forms the R2 S3 endpoint host."
}

variable "r2_access_key_id" {
  type        = string
  description = "R2 S3 access key id (CLOUDFLARE_R2_ACCESS_KEY_ID)."
  sensitive   = true
}

variable "r2_secret_access_key" {
  type        = string
  description = "R2 S3 secret access key (CLOUDFLARE_R2_SECRET_ACCESS_KEY)."
  sensitive   = true
}

variable "bucket_name" {
  type        = string
  description = "Name of the raw-data bucket."
  default     = "atlas-raw"
}

variable "cloudflare_api_token" {
  type        = string
  description = "Cloudflare API token with Workers R2 Storage Write and Workers R2 Data Catalog Write permissions."
  sensitive   = true
}

variable "bronze_iceberg_bucket_name" {
  type        = string
  description = "Name of the v2 Bronze Apache Iceberg bucket."
  default     = "atlas-bronze-iceberg"
}

variable "serving_bucket_name" {
  type        = string
  description = "Name of the v2 Gold Parquet serving bucket."
  default     = "atlas-serving"
}

variable "r2_location" {
  type        = string
  description = "Best-effort R2 location hint for v2 buckets."
  default     = "weur"
}
