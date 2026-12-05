"""Unified dagster-dbt orchestration for Silver staging views and Gold marts."""

import os
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from dagster import AssetExecutionContext, AssetKey
from dagster_dbt import (
    DagsterDbtTranslator,
    DagsterDbtTranslatorSettings,
    DbtCliResource,
    DbtProject,
    dbt_assets,
)

# pipelines/atlas/assets/warehouse/dbt_assets.py -> repo root is four levels up.
REPO_ROOT = Path(__file__).resolve().parents[4]
DBT_PROJECT_DIR = REPO_ROOT / "models"
# 1. Bypass Windows uv script trampolines that fail inside Dagster subprocesses.
DBT_EXECUTABLE = str(REPO_ROOT / "scripts" / "dbt_cli.cmd") if os.name == "nt" else "dbt"


class AtlasDbtTranslator(DagsterDbtTranslator):
    """Map dbt sources and models into the unified Dagster asset graph."""

    def get_asset_key(self, dbt_resource_props: Mapping[str, Any]) -> AssetKey:
        """Route ``bronze.llm_rewrites`` and ``ml.*`` sources to upstream Dagster assets."""
        resource_type = dbt_resource_props.get("resource_type")
        source_name = dbt_resource_props.get("source_name")
        name = dbt_resource_props.get("name")
        # 1. Connect stg_llm_rewrites and stg_llm_rewrite_eval directly without cycles.
        if resource_type == "source" and source_name == "bronze":
            if name == "llm_rewrites":
                return AssetKey("protein_llm_rewrites")
            if name == "llm_rewrite_eval":
                return AssetKey("llm_rewrite_eval")
        # 2. Connect Phase 2/3 serving marts to upstream ML assets cleanly.
        if resource_type == "source" and source_name == "ml":
            if name == "fact_embedding":
                return AssetKey("protein_embeddings")
            if name == "fact_protein_neighbor":
                return AssetKey("protein_neighbors")
            if name == "fact_variant_esm2_score":
                return AssetKey("clinvar_esm2_scores")
        return super().get_asset_key(dbt_resource_props)


def _init_dbt_project() -> DbtProject:
    """Create the DbtProject handle and ensure manifest.json is compiled offline-safe."""
    # 1. Parse against target='ci' when MOTHERDUCK_TOKEN is absent so tests run offline.
    parse_target = "dev" if os.environ.get("MOTHERDUCK_TOKEN") else "ci"
    project = DbtProject(
        project_dir=DBT_PROJECT_DIR,
        profiles_dir=DBT_PROJECT_DIR,
        target=parse_target,
    )
    project.prepare_if_dev()
    # 2. Auto-compile manifest.json on fresh checkouts when prepare_if_dev skips.
    if not project.manifest_path.exists():
        subprocess.run(
            [
                sys.executable,
                "-W",
                "ignore::RuntimeWarning:runpy",
                "-m",
                "dbt.cli.main",
                "parse",
                "--quiet",
                "--project-dir",
                str(DBT_PROJECT_DIR),
                "--profiles-dir",
                str(DBT_PROJECT_DIR),
                "--target",
                parse_target,
            ],
            check=True,
        )
    return project


dbt_project = _init_dbt_project()
atlas_dbt_translator = AtlasDbtTranslator(
    settings=DagsterDbtTranslatorSettings(enable_asset_checks=True)
)


@dbt_assets(
    manifest=dbt_project.manifest_path,
    project=dbt_project,
    dagster_dbt_translator=atlas_dbt_translator,
)
def atlas_dbt_assets(context: AssetExecutionContext, dbt: DbtCliResource) -> Any:
    """Materialize dbt seeds, staging views, Gold marts, and schema tests.

    Produces: Silver staging views and Gold dimension/fact tables in MotherDuck.
    Depends on: synced ``bronze.*`` tables and ``protein_llm_rewrites``.
    Lands at: MotherDuck ``atlas.main.*``.
    """
    target = os.environ.get("ATLAS_DBT_TARGET", "dev")
    yield from dbt.cli(["build", "--target", target], context=context).stream()  # pyright: ignore[reportUnknownMemberType]
