"""Open Targets ingest: current v26.03 datasets plus historical 25.03/25.09/26.03 snapshots.

Current v26.03 datasets:
  - target                           -> Ensembl metadata, UniProt key, tractability, safety
  - disease                          -> EFO ontology with parents and therapeutic areas
  - association_overall_direct       -> overall gene-disease confidence scores
  - association_by_datasource_direct -> datasource-level scores (genetic, somatic, drug, lit, RNA)
  - clinical_target                  -> drug-target associations with clinical stage
  - drug_molecule                    -> preferred drug names and modality
  - drug_mechanism_of_action         -> drug mechanism of action and actionType

Historical multi-release datasets (25.03, 25.09, 26.03) feed Iceberg Bronze
time-travel snapshots and downstream SCD Type 2 ``dbt snapshots``.
"""

import io
import re
from typing import Any, Literal

import httpx
import polars as pl
from dagster import AssetExecutionContext, MaterializeResult, MetadataValue, asset

from atlas.logging import logger
from atlas.resources.iceberg import IcebergResource

OT_VERSION = "26.03"
OT_HISTORICAL_VERSIONS: tuple[str, ...] = ("25.03", "25.09", "25.12", "26.03")
_OT_FTP_BASE = "https://ftp.ebi.ac.uk/pub/databases/opentargets/platform"

OT_TARGETS_COLUMNS = [
    "id",
    "approvedSymbol",
    "approvedName",
    "proteinIds",
    "tractability",
    "safetyLiabilities",
]
OT_DISEASES_COLUMNS = ["id", "name", "parents", "therapeuticAreas", "ontology"]
OT_ASSOCIATIONS_COLUMNS = ["diseaseId", "targetId", "associationScore"]
OT_ASSOC_DATASOURCE_COLUMNS = [
    "diseaseId",
    "targetId",
    "aggregationValue",
    "associationScore",
    "evidenceCount",
]
OT_DRUGS_COLUMNS = ["drugId", "targetId", "diseases", "maxClinicalStage"]
OT_DRUG_MOLECULES_COLUMNS = ["id", "name", "drugType", "parentId"]
OT_DRUG_WARNINGS_COLUMNS = ["chemblIds", "warningType"]
OT_DRUG_MOA_COLUMNS = ["actionType", "mechanismOfAction", "chemblIds", "targets"]

CLINICAL_STAGE_TO_PHASE: dict[str, int | None] = {
    "APPROVAL": 4,
    "PHASE_3": 3,
    "PHASE_2_3": 2,
    "PHASE_2": 2,
    "PHASE_1_2": 1,
    "PHASE_1": 1,
    "EARLY_PHASE_1": 0,
    "IND": 0,
    "PREAPPROVAL": 0,
    "PRECLINICAL": 0,
    "UNKNOWN": None,
}

HISTORY_ASSOCIATION_MIN_SCORE = 0.1


def list_parts(client: httpx.Client, dataset_url: str) -> list[str]:
    """Return Parquet file names in an OT dataset directory."""
    resp = client.get(dataset_url, follow_redirects=True, timeout=60.0)
    resp.raise_for_status()
    return re.findall(r'href="([^"?/][^"]+\.parquet)"', resp.text)


def fetch_dataset(
    client: httpx.Client,
    dataset: str,
    columns: list[str],
    *,
    version: str = OT_VERSION,
) -> pl.DataFrame:
    """Download all Parquet files for one OT dataset, select columns, concatenate."""
    dataset_url = f"{_OT_FTP_BASE}/{version}/output/{dataset}/"
    part_names = list_parts(client, dataset_url)
    if not part_names:
        raise RuntimeError(
            f"No Parquet files found for Open Targets dataset '{dataset}' "
            f"at {dataset_url}. Verify version='{version}' and dataset name."
        )

    frames: list[pl.DataFrame] = []
    for name in part_names:
        url = f"{dataset_url}{name}"
        resp = client.get(url, follow_redirects=True, timeout=300.0)
        resp.raise_for_status()
        part_df = pl.read_parquet(io.BytesIO(resp.content)).select(columns)  # pyright: ignore[reportUnknownMemberType]
        frames.append(part_df)
        logger.info("OT %s %s: loaded %s (%d rows)", version, dataset, name, part_df.height)

    return pl.concat(frames)


def normalize_association_history_df(df: pl.DataFrame, release: str) -> pl.DataFrame:
    """Normalize OT 25.03/25.09/26.03 overall associations into a unified history frame."""
    score_col = "associationScore" if "associationScore" in df.columns else "score"
    if score_col not in df.columns:
        raise RuntimeError(f"Missing score/associationScore column in OT {release} associations.")

    # 1. Floor at 0.1 and keep one max-score row per (release, targetId, diseaseId).
    return (
        df.select(
            pl.lit(release).alias("release_version"),
            pl.col("targetId").cast(pl.String),
            pl.col("diseaseId").cast(pl.String),
            pl.col(score_col).cast(pl.Float64).alias("overall_score"),
        )
        .filter(pl.col("overall_score") >= HISTORY_ASSOCIATION_MIN_SCORE)
        .group_by(["release_version", "targetId", "diseaseId"])
        .agg(pl.col("overall_score").max())
    )


def normalize_drug_phase_history_df(df: pl.DataFrame, release: str) -> pl.DataFrame:
    """Normalize OT 25.03/25.09 known_drug and 26.03 clinical_target phase history."""
    # 1. Map numeric phase (pre-26.03) or string maxClinicalStage (26.03+) with schema epoch.
    if "maxClinicalStage" in df.columns:
        unknown = (
            set(df["maxClinicalStage"].drop_nulls().unique().to_list())
            - CLINICAL_STAGE_TO_PHASE.keys()
        )
        if unknown:
            raise RuntimeError(f"Unexpected maxClinicalStage values in OT {release}: {unknown}")
        mapped = df.select(
            pl.lit(release).alias("release_version"),
            pl.lit("clinical_target").alias("schema_epoch"),
            pl.col("drugId").cast(pl.String),
            pl.col("targetId").cast(pl.String),
            pl.col("maxClinicalStage")
            .replace_strict(CLINICAL_STAGE_TO_PHASE, return_dtype=pl.Int16)
            .alias("max_phase"),
        )
    elif "phase" in df.columns:
        mapped = df.select(
            pl.lit(release).alias("release_version"),
            pl.lit("known_drug").alias("schema_epoch"),
            pl.col("drugId").cast(pl.String),
            pl.col("targetId").cast(pl.String),
            pl.col("phase").floor().cast(pl.Int16).alias("max_phase"),
        )
    else:
        raise RuntimeError(f"Missing phase/maxClinicalStage column in OT {release} drugs.")

    # 2. Aggregate to the highest observed phase per (release, schema_epoch, drugId, targetId).
    return mapped.group_by(["release_version", "schema_epoch", "drugId", "targetId"]).agg(
        pl.col("max_phase").max()
    )


def _ingest_ot_table(
    context: AssetExecutionContext,
    iceberg: IcebergResource,
    *,
    dataset: str,
    columns: list[str],
    table_name: str,
) -> MaterializeResult[Any]:
    """Fetch one Open Targets v26.03 dataset and commit it to Bronze Iceberg."""
    # 1. Download and project the required Open Targets Parquet columns.
    with httpx.Client(timeout=120.0) as client:
        df = fetch_dataset(client, dataset, columns, version=OT_VERSION)

    # 2. Commit the snapshot to Bronze Iceberg tagged with OT_VERSION.
    snapshot_id = iceberg.write_table(df, table_name, release=OT_VERSION)
    context.log.info(
        "Wrote %d OT %s rows to %s.%s (snapshot %d)",
        df.height,
        dataset,
        iceberg.namespace,
        table_name,
        snapshot_id,
    )
    return MaterializeResult(
        metadata={
            "num_records": MetadataValue.int(df.height),
            "ot_version": MetadataValue.text(OT_VERSION),
            "iceberg_table": MetadataValue.text(f"{iceberg.namespace}.{table_name}"),
            "snapshot_id": MetadataValue.int(snapshot_id),
            "preview": MetadataValue.md(f"```\n{df.head(5)}\n```"),
        }
    )


@asset(group_name="ingest", compute_kind="python")
def ot_targets_raw(
    context: AssetExecutionContext, iceberg: IcebergResource
) -> MaterializeResult[Any]:
    """Open Targets target metadata, tractability, and safety -> Bronze Iceberg.

    Produces: Iceberg table with Ensembl IDs, symbols, proteinIds, tractability, safety.
    Depends on: Open Targets EBI FTP v26.03 ``target/`` dataset and Iceberg.
    Lands at: ``bronze.ot_targets`` in R2 Data Catalog.
    """
    return _ingest_ot_table(
        context,
        iceberg,
        dataset="target",
        columns=OT_TARGETS_COLUMNS,
        table_name="ot_targets",
    )


@asset(group_name="ingest", compute_kind="python")
def ot_diseases_raw(
    context: AssetExecutionContext, iceberg: IcebergResource
) -> MaterializeResult[Any]:
    """Open Targets disease ontology with hierarchy parents -> Bronze Iceberg.

    Produces: Iceberg table with EFO IDs, names, parents, therapeuticAreas, ontology flags.
    Depends on: Open Targets EBI FTP v26.03 ``disease/disease.parquet`` and Iceberg.
    Lands at: ``bronze.ot_diseases`` in R2 Data Catalog.
    """
    return _ingest_ot_table(
        context,
        iceberg,
        dataset="disease",
        columns=OT_DISEASES_COLUMNS,
        table_name="ot_diseases",
    )


@asset(group_name="ingest", compute_kind="python")
def ot_associations_raw(
    context: AssetExecutionContext, iceberg: IcebergResource
) -> MaterializeResult[Any]:
    """Open Targets overall gene-disease associations -> Bronze Iceberg.

    Produces: Iceberg table of (diseaseId, targetId, associationScore) triples.
    Depends on: OT EBI FTP v26.03 ``association_overall_direct/`` and Iceberg.
    Lands at: ``bronze.ot_associations`` in R2 Data Catalog.
    """
    return _ingest_ot_table(
        context,
        iceberg,
        dataset="association_overall_direct",
        columns=OT_ASSOCIATIONS_COLUMNS,
        table_name="ot_associations",
    )


@asset(group_name="ingest", compute_kind="python")
def ot_associations_datasource_raw(
    context: AssetExecutionContext, iceberg: IcebergResource
) -> MaterializeResult[Any]:
    """Open Targets datasource-level gene-disease evidence -> Bronze Iceberg.

    Produces: Iceberg table splitting genetic, somatic, drug, literature, and RNA channels.
    Depends on: OT EBI FTP v26.03 ``association_by_datasource_direct/`` and Iceberg.
    Lands at: ``bronze.ot_associations_datasource`` in R2 Data Catalog.
    """
    return _ingest_ot_table(
        context,
        iceberg,
        dataset="association_by_datasource_direct",
        columns=OT_ASSOC_DATASOURCE_COLUMNS,
        table_name="ot_associations_datasource",
    )


@asset(group_name="ingest", compute_kind="python")
def ot_drugs_raw(
    context: AssetExecutionContext, iceberg: IcebergResource
) -> MaterializeResult[Any]:
    """Open Targets drug-target associations -> Bronze Iceberg.

    Produces: Iceberg table of drug-target triples from ``clinical_target``.
    Depends on: OT EBI FTP v26.03 ``clinical_target/clinical_target.parquet`` and Iceberg.
    Lands at: ``bronze.ot_drugs`` in R2 Data Catalog.
    """
    return _ingest_ot_table(
        context,
        iceberg,
        dataset="clinical_target",
        columns=OT_DRUGS_COLUMNS,
        table_name="ot_drugs",
    )


def enrich_drug_molecules_with_warnings(
    molecules_df: pl.DataFrame,
    warnings_df: pl.DataFrame,
) -> pl.DataFrame:
    """Join Open Targets 26.03 drug_warning flags onto drug_molecule rows.

    Propagates withdrawal and black-box warning flags from ``parentId`` to child
    salt formulations when ``parentId`` is present, then drops ``parentId`` to
    preserve the canonical Bronze molecule schema.
    """
    base_cols = ["id", "name", "drugType"]
    # 1. Default warning flags to False when warnings_df is empty.
    if warnings_df.is_empty():
        return molecules_df.select(base_cols).with_columns(
            pl.lit(False).alias("hasBeenWithdrawn"),
            pl.lit(False).alias("blackBoxWarning"),
        )

    # 2. Explode chemblIds and aggregate withdrawn/black-box flags per drug ID.
    flags = (
        warnings_df.select(
            pl.col("chemblIds").alias("id"),
            pl.col("warningType").cast(pl.String),
        )
        .explode("id", empty_as_null=True)
        .filter(pl.col("id").is_not_null())
        .group_by("id")
        .agg(
            (pl.col("warningType") == "Withdrawn").any().alias("_self_withdrawn"),
            (pl.col("warningType") == "Black Box Warning").any().alias("_self_bb"),
        )
    )

    # 3. Join direct flags and propagate parent flags to child salts via parentId.
    joined = molecules_df.join(flags, on="id", how="left")
    if "parentId" in molecules_df.columns:
        parent_flags = flags.rename(
            {
                "id": "parentId",
                "_self_withdrawn": "_parent_withdrawn",
                "_self_bb": "_parent_bb",
            }
        )
        joined = joined.join(parent_flags, on="parentId", how="left")
        withdrawn_expr = pl.col("_self_withdrawn").fill_null(False) | pl.col(
            "_parent_withdrawn"
        ).fill_null(False)
        bb_expr = pl.col("_self_bb").fill_null(False) | pl.col("_parent_bb").fill_null(False)
    else:
        withdrawn_expr = pl.col("_self_withdrawn").fill_null(False)
        bb_expr = pl.col("_self_bb").fill_null(False)

    return joined.select(
        *base_cols,
        withdrawn_expr.cast(pl.Boolean).alias("hasBeenWithdrawn"),
        bb_expr.cast(pl.Boolean).alias("blackBoxWarning"),
    )


@asset(group_name="ingest", compute_kind="python")
def ot_drug_molecules_raw(
    context: AssetExecutionContext, iceberg: IcebergResource
) -> MaterializeResult[Any]:
    """Open Targets drug molecule metadata enriched with withdrawal/warning flags -> Iceberg.

    Produces: Iceberg table of (id, name, drugType, hasBeenWithdrawn, blackBoxWarning).
    Depends on: OT EBI FTP v26.03 ``drug_molecule/`` and ``drug_warning/`` plus Iceberg.
    Lands at: ``bronze.ot_drug_molecules`` in R2 Data Catalog.
    """
    # 1. Fetch drug_molecule and drug_warning datasets from Open Targets v26.03.
    with httpx.Client(timeout=120.0) as client:
        molecules_df = fetch_dataset(
            client, "drug_molecule", OT_DRUG_MOLECULES_COLUMNS, version=OT_VERSION
        )
        warnings_df = fetch_dataset(
            client, "drug_warning", OT_DRUG_WARNINGS_COLUMNS, version=OT_VERSION
        )

    # 2. Enrich molecules with boolean withdrawal and black-box flags and commit to Iceberg.
    df = enrich_drug_molecules_with_warnings(molecules_df, warnings_df)
    snapshot_id = iceberg.write_table(df, "ot_drug_molecules", release=OT_VERSION)
    context.log.info(
        "Wrote %d OT drug_molecule rows (%d withdrawn, %d black-box) to %s.ot_drug_molecules "
        "(snapshot %d)",
        df.height,
        int(df["hasBeenWithdrawn"].sum()),
        int(df["blackBoxWarning"].sum()),
        iceberg.namespace,
        snapshot_id,
    )
    return MaterializeResult(
        metadata={
            "num_records": MetadataValue.int(df.height),
            "num_withdrawn": MetadataValue.int(int(df["hasBeenWithdrawn"].sum())),
            "num_black_box": MetadataValue.int(int(df["blackBoxWarning"].sum())),
            "ot_version": MetadataValue.text(OT_VERSION),
            "iceberg_table": MetadataValue.text(f"{iceberg.namespace}.ot_drug_molecules"),
            "snapshot_id": MetadataValue.int(snapshot_id),
            "preview": MetadataValue.md(f"```\n{df.head(5)}\n```"),
        }
    )


@asset(group_name="ingest", compute_kind="python")
def ot_drug_moa_raw(
    context: AssetExecutionContext, iceberg: IcebergResource
) -> MaterializeResult[Any]:
    """Open Targets drug mechanism of action -> Bronze Iceberg.

    Produces: Iceberg table of (actionType, mechanismOfAction, chemblIds, targets).
    Depends on: OT EBI FTP v26.03 ``drug_mechanism_of_action/`` and Iceberg.
    Lands at: ``bronze.ot_drug_moa`` in R2 Data Catalog.
    """
    return _ingest_ot_table(
        context,
        iceberg,
        dataset="drug_mechanism_of_action",
        columns=OT_DRUG_MOA_COLUMNS,
        table_name="ot_drug_moa",
    )


@asset(group_name="ingest", compute_kind="python")
def ot_associations_history_raw(
    context: AssetExecutionContext, iceberg: IcebergResource
) -> MaterializeResult[Any]:
    """Historical multi-release OT gene-disease scores (25.03, 25.09, 26.03) -> Bronze Iceberg.

    Produces: Multi-snapshot Iceberg table for SCD2 evidence tracking.
    Depends on: OT EBI FTP releases 25.03, 25.09, 26.03 ``association_overall_direct``.
    Lands at: ``bronze.ot_associations_history`` in R2 Data Catalog.
    """
    total_rows = 0
    last_snapshot = -1
    with httpx.Client(timeout=180.0) as client:
        for idx, release in enumerate(OT_HISTORICAL_VERSIONS):
            cols = (
                ["diseaseId", "targetId", "associationScore"]
                if release >= "26.03"
                else ["diseaseId", "targetId", "score"]
            )
            raw_df = fetch_dataset(client, "association_overall_direct", cols, version=release)
            norm_df = normalize_association_history_df(raw_df, release)
            mode: Literal["overwrite", "append"] = "overwrite" if idx == 0 else "append"
            last_snapshot = iceberg.write_table(
                norm_df, "ot_associations_history", release=release, mode=mode
            )
            total_rows += norm_df.height
            context.log.info(
                "Committed OT %s associations history (%d rows, snapshot %d)",
                release,
                norm_df.height,
                last_snapshot,
            )

    return MaterializeResult(
        metadata={
            "num_records": MetadataValue.int(total_rows),
            "releases": MetadataValue.text(", ".join(OT_HISTORICAL_VERSIONS)),
            "iceberg_table": MetadataValue.text(f"{iceberg.namespace}.ot_associations_history"),
            "snapshot_id": MetadataValue.int(last_snapshot),
        }
    )


@asset(group_name="ingest", compute_kind="python")
def ot_drug_phase_history_raw(
    context: AssetExecutionContext, iceberg: IcebergResource
) -> MaterializeResult[Any]:
    """Historical multi-release OT drug-target clinical phases (25.03, 25.09, 26.03) -> Iceberg.

    Produces: Multi-snapshot Iceberg table for SCD2 phase advancement tracking.
    Depends on: OT 25.03/25.09 ``known_drug`` and 26.03 ``clinical_target``.
    Lands at: ``bronze.ot_drug_phase_history`` in R2 Data Catalog.
    """
    total_rows = 0
    last_snapshot = -1
    with httpx.Client(timeout=180.0) as client:
        for idx, release in enumerate(OT_HISTORICAL_VERSIONS):
            if release >= "26.03":
                dataset = "clinical_target"
                cols = ["drugId", "targetId", "maxClinicalStage"]
            else:
                dataset = "known_drug"
                cols = ["drugId", "targetId", "phase"]
            raw_df = fetch_dataset(client, dataset, cols, version=release)
            norm_df = normalize_drug_phase_history_df(raw_df, release)
            mode: Literal["overwrite", "append"] = "overwrite" if idx == 0 else "append"
            last_snapshot = iceberg.write_table(
                norm_df, "ot_drug_phase_history", release=release, mode=mode
            )
            total_rows += norm_df.height
            context.log.info(
                "Committed OT %s drug phase history (%d rows, snapshot %d)",
                release,
                norm_df.height,
                last_snapshot,
            )

    return MaterializeResult(
        metadata={
            "num_records": MetadataValue.int(total_rows),
            "releases": MetadataValue.text(", ".join(OT_HISTORICAL_VERSIONS)),
            "iceberg_table": MetadataValue.text(f"{iceberg.namespace}.ot_drug_phase_history"),
            "snapshot_id": MetadataValue.int(last_snapshot),
        }
    )
