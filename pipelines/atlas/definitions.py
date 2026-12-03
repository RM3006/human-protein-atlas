"""Dagster code location: wires Bronze Iceberg, sync bridge, ML/LLM, dbt, and serving export.

Loads ``.env.local`` into the process environment so the ``dagster`` CLI and the
webserver pick up R2, Iceberg, MotherDuck, and Anthropic credentials without a
third-party dotenv dependency.
"""

from pathlib import Path

from dagster import (
    Definitions,
    EnvVar,
    # has untyped **kwargs in dagster's stubs:
    load_assets_from_package_module,  # pyright: ignore[reportUnknownVariableType]
)
from dagster_dbt import DbtCliResource

from atlas.assets import ingest, llm, ml
from atlas.assets.checks import all_asset_checks
from atlas.assets.warehouse.bronze_sync import bronze_sync_assets
from atlas.assets.warehouse.dbt_assets import (
    DBT_EXECUTABLE,
    DBT_PROJECT_DIR,
    atlas_dbt_assets,
)
from atlas.assets.warehouse.serving_export import export_serving_marts
from atlas.resources.iceberg import IcebergResource
from atlas.resources.r2 import R2Resource
from atlas.sensors import upstream_release_sensor


def _load_env_local() -> None:
    """Populate os.environ from the repo-root ``.env.local`` (no overwrite)."""
    import os

    # pipelines/atlas/definitions.py -> repo root is three levels up.
    env_path = Path(__file__).resolve().parents[2] / ".env.local"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


_load_env_local()

defs = Definitions(
    assets=[  # pyright: ignore[reportArgumentType]
        *load_assets_from_package_module(ingest),
        *bronze_sync_assets,
        atlas_dbt_assets,
        *load_assets_from_package_module(ml),
        *load_assets_from_package_module(llm),
        export_serving_marts,
    ],
    asset_checks=all_asset_checks,
    sensors=[upstream_release_sensor],
    resources={
        "r2": R2Resource(
            account_id=EnvVar("CLOUDFLARE_ACCOUNT_ID"),
            access_key_id=EnvVar("CLOUDFLARE_R2_ACCESS_KEY_ID"),
            secret_access_key=EnvVar("CLOUDFLARE_R2_SECRET_ACCESS_KEY"),
            bucket="atlas-raw",
        ),
        "r2_serving": R2Resource(
            account_id=EnvVar("CLOUDFLARE_ACCOUNT_ID"),
            access_key_id=EnvVar("CLOUDFLARE_R2_ACCESS_KEY_ID"),
            secret_access_key=EnvVar("CLOUDFLARE_R2_SECRET_ACCESS_KEY"),
            bucket="atlas-serving",
        ),
        "iceberg": IcebergResource(
            catalog_uri=EnvVar("CLOUDFLARE_ICEBERG_CATALOG_URI"),
            warehouse=EnvVar("CLOUDFLARE_ICEBERG_WAREHOUSE"),
            token=EnvVar("CLOUDFLARE_API_TOKEN"),
        ),
        "dbt": DbtCliResource(
            project_dir=DBT_PROJECT_DIR,
            profiles_dir=DBT_PROJECT_DIR,
            dbt_executable=DBT_EXECUTABLE,
        ),
    },
)
