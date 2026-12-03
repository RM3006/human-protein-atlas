# The Bronze raw-data bucket. Every ingest asset writes Parquet here under
# {source}/v{version}/ (see docs/protein_atlas_data_source_manifest.md).
resource "aws_s3_bucket" "atlas_raw" {
  bucket = var.bucket_name
}

# 1. Provision the v2 Bronze Iceberg bucket in default jurisdiction for Basin Catalog compatibility.
resource "cloudflare_r2_bucket" "atlas_bronze_iceberg" {
  account_id    = var.cloudflare_account_id
  name          = var.bronze_iceberg_bucket_name
  location      = var.r2_location
  jurisdiction  = "default"
  storage_class = "Standard"
}

# 2. Enable R2 Data Catalog (Basin Catalog) on the v2 Bronze Iceberg bucket.
resource "cloudflare_r2_data_catalog" "atlas_bronze_iceberg" {
  account_id  = var.cloudflare_account_id
  bucket_name = cloudflare_r2_bucket.atlas_bronze_iceberg.name
}

# 3. Abort orphaned multipart uploads on the Bronze Iceberg bucket after 7 days.
resource "cloudflare_r2_bucket_lifecycle" "atlas_bronze_iceberg" {
  account_id  = var.cloudflare_account_id
  bucket_name = cloudflare_r2_bucket.atlas_bronze_iceberg.name

  rules = [
    {
      id      = "abort-incomplete-multipart-uploads"
      enabled = true
      conditions = {
        prefix = ""
      }
      abort_multipart_uploads_transition = {
        condition = {
          type    = "Age"
          max_age = 604800
        }
      }
    }
  ]
}

# 4. Provision the v2 Gold Parquet serving bucket queried by Streamlit.
resource "cloudflare_r2_bucket" "atlas_serving" {
  account_id    = var.cloudflare_account_id
  name          = var.serving_bucket_name
  location      = var.r2_location
  jurisdiction  = "default"
  storage_class = "Standard"
}

# 5. Abort orphaned multipart uploads on the serving bucket after 7 days.
resource "cloudflare_r2_bucket_lifecycle" "atlas_serving" {
  account_id  = var.cloudflare_account_id
  bucket_name = cloudflare_r2_bucket.atlas_serving.name

  rules = [
    {
      id      = "abort-incomplete-multipart-uploads"
      enabled = true
      conditions = {
        prefix = ""
      }
      abort_multipart_uploads_transition = {
        condition = {
          type    = "Age"
          max_age = 604800
        }
      }
    }
  ]
}
