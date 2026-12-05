"""ChEMBL ingest: target UniProt mapping plus filtered human single-protein bioactivity.

``chembl_targets_raw`` ingests ``chembl_uniprot_mapping.txt`` to populate
``dim_protein.chembl_target_id``.
``chembl_bioactivity_raw`` streams ``chembl_37_sqlite.tar.gz`` locally, extracts
the SQLite database into a temporary directory, filters to human single-protein
activities with non-null ``pchembl_value`` (~1.5M-3M rows), deletes the temp DB
immediately, and lands the compact result into ``bronze.chembl_bioactivity``.
"""

import io
import shutil
import sqlite3
import tarfile
import tempfile
from pathlib import Path
from typing import Any

import duckdb
import httpx
import polars as pl
from dagster import AssetExecutionContext, MaterializeResult, MetadataValue, asset

from atlas.logging import logger
from atlas.resources.http import IterBytesIO
from atlas.resources.iceberg import IcebergResource

CHEMBL_VERSION = "37"
CHEMBL_MAPPING_URL = (
    "https://ftp.ebi.ac.uk/pub/databases/chembl/ChEMBLdb/latest/chembl_uniprot_mapping.txt"
)
CHEMBL_SQLITE_URL = (
    f"https://ftp.ebi.ac.uk/pub/databases/chembl/ChEMBLdb/latest/"
    f"chembl_{CHEMBL_VERSION}_sqlite.tar.gz"
)
CHEMBL_FETCH_CHUNK = 100_000

TARGET_RAW_SCHEMA: dict[str, pl.DataType] = {
    "uniprot_accession": pl.String(),
    "chembl_target_id": pl.String(),
    "target_name": pl.String(),
    "target_type": pl.String(),
}

BIOACTIVITY_RAW_SCHEMA: dict[str, pl.DataType] = {
    "chembl_id": pl.String(),
    "uniprot_accession": pl.String(),
    "chembl_target_id": pl.String(),
    "standard_type": pl.String(),
    "assay_type": pl.String(),
    "confidence_score": pl.Int16(),
    "pchembl_value": pl.Float64(),
    "standard_value": pl.Float64(),
    "standard_units": pl.String(),
}

CHEMBL_BIOACTIVITY_SQL = """
SELECT
    md.chembl_id                       AS chembl_id,
    cs.accession                       AS uniprot_accession,
    td.chembl_id                       AS chembl_target_id,
    act.standard_type                  AS standard_type,
    a.assay_type                       AS assay_type,
    CAST(a.confidence_score AS INT)    AS confidence_score,
    CAST(act.pchembl_value AS DOUBLE)  AS pchembl_value,
    CAST(act.standard_value AS DOUBLE) AS standard_value,
    act.standard_units                 AS standard_units
FROM activities act
INNER JOIN assays a
    ON act.assay_id = a.assay_id
INNER JOIN target_dictionary td
    ON a.tid = td.tid
INNER JOIN target_components tc
    ON td.tid = tc.tid
INNER JOIN component_sequences cs
    ON tc.component_id = cs.component_id
INNER JOIN molecule_dictionary md
    ON act.molregno = md.molregno
WHERE td.organism = 'Homo sapiens'
  AND td.target_type = 'SINGLE PROTEIN'
  AND act.pchembl_value IS NOT NULL
  AND cs.accession IS NOT NULL
  AND act.standard_relation = '='
  AND a.confidence_score >= 8
  AND act.data_validity_comment IS NULL
  AND COALESCE(act.potential_duplicate, 0) = 0
  AND act.standard_type IN ('IC50', 'Ki', 'Kd', 'EC50')
  AND a.assay_type IN ('B', 'F')
"""


def parse_chembl_uniprot_mapping(content: bytes) -> pl.DataFrame:
    """Parse ChEMBL ``chembl_uniprot_mapping.txt`` prioritizing SINGLE PROTEIN targets."""
    rows: list[tuple[str, str, str, str]] = []
    # 1. Parse tab-delimited mapping lines while skipping comment headers.
    for line in content.decode("utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split("\t")
        if len(parts) < 4:
            continue
        rows.append((parts[0], parts[1], parts[2], parts[3]))

    if not rows:
        raise RuntimeError("ChEMBL UniProt mapping produced zero rows.")

    df = pl.DataFrame(
        {
            "uniprot_accession": [r[0] for r in rows],
            "chembl_target_id": [r[1] for r in rows],
            "target_name": [r[2] for r in rows],
            "target_type": [r[3] for r in rows],
        },
        schema=TARGET_RAW_SCHEMA,
    )
    # 2. Prefer SINGLE PROTEIN target IDs over complexes when deduplicating per UniProt.
    return (
        df.with_columns((pl.col("target_type") == "SINGLE PROTEIN").alias("_is_single_protein"))
        .sort(
            by=["uniprot_accession", "_is_single_protein", "chembl_target_id"],
            descending=[False, True, False],
        )
        .unique(subset=["uniprot_accession"], keep="first", maintain_order=True)
        .drop("_is_single_protein")
    )


def _filter_via_duckdb(db_path: Path) -> pl.DataFrame:
    """Query the local ChEMBL SQLite DB via DuckDB vectorized hash joins."""
    escaped = db_path.as_posix().replace("'", "''")
    conn = duckdb.connect()
    try:
        conn.execute(f"ATTACH '{escaped}' AS ch (TYPE SQLITE, READ_ONLY)")
        query = """
        SELECT
            CAST(md.chembl_id AS VARCHAR)      AS chembl_id,
            CAST(cs.accession AS VARCHAR)      AS uniprot_accession,
            CAST(td.chembl_id AS VARCHAR)      AS chembl_target_id,
            CAST(act.standard_type AS VARCHAR) AS standard_type,
            CAST(a.assay_type AS VARCHAR)      AS assay_type,
            CAST(a.confidence_score AS SMALLINT) AS confidence_score,
            CAST(act.pchembl_value AS DOUBLE)  AS pchembl_value,
            CAST(act.standard_value AS DOUBLE) AS standard_value,
            CAST(act.standard_units AS VARCHAR) AS standard_units
        FROM ch.activities act
        INNER JOIN ch.assays a
            ON act.assay_id = a.assay_id
        INNER JOIN ch.target_dictionary td
            ON a.tid = td.tid
        INNER JOIN ch.target_components tc
            ON td.tid = tc.tid
        INNER JOIN ch.component_sequences cs
            ON tc.component_id = cs.component_id
        INNER JOIN ch.molecule_dictionary md
            ON act.molregno = md.molregno
        WHERE td.organism = 'Homo sapiens'
          AND td.target_type = 'SINGLE PROTEIN'
          AND act.pchembl_value IS NOT NULL
          AND cs.accession IS NOT NULL
          AND act.standard_relation = '='
          AND a.confidence_score >= 8
          AND act.data_validity_comment IS NULL
          AND COALESCE(act.potential_duplicate, 0) = 0
          AND act.standard_type IN ('IC50', 'Ki', 'Kd', 'EC50')
          AND a.assay_type IN ('B', 'F')
        """
        return conn.execute(query).pl().cast(BIOACTIVITY_RAW_SCHEMA)  # pyright: ignore[reportArgumentType]
    finally:
        conn.close()


def filter_chembl_sqlite(db_path: Path, *, batch_size: int = CHEMBL_FETCH_CHUNK) -> pl.DataFrame:
    """Query a ChEMBL SQLite DB locally via DuckDB, falling back to sqlite3 when needed."""
    # 1. Prefer DuckDB sqlite_scanner so multi-way ChEMBL joins run in seconds via hash joins.
    try:
        return _filter_via_duckdb(db_path)
    except duckdb.Error as exc:
        logger.warning("DuckDB sqlite scan unavailable (%s); falling back to sqlite3.", exc)

    # 2. Fall back to bounded sqlite3 batches when DuckDB cannot load the sqlite extension.
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    frames: list[pl.DataFrame] = []
    try:
        cursor = conn.execute(CHEMBL_BIOACTIVITY_SQL)
        while True:
            batch = cursor.fetchmany(batch_size)
            if not batch:
                break
            frames.append(pl.DataFrame(batch, schema=BIOACTIVITY_RAW_SCHEMA, orient="row"))
    finally:
        conn.close()

    if not frames:
        return pl.DataFrame(schema=BIOACTIVITY_RAW_SCHEMA)

    return pl.concat(frames)


def _stream_extract_chembl_db(client: httpx.Client, dest_dir: Path) -> Path:
    """Stream ``chembl_37_sqlite.tar.gz`` and extract only the ``.db`` file to ``dest_dir``."""
    db_path: Path | None = None
    with client.stream(
        "GET",
        CHEMBL_SQLITE_URL,
        follow_redirects=True,
        timeout=1800.0,
        headers={"Accept-Encoding": "identity"},
    ) as response:
        response.raise_for_status()
        raw = IterBytesIO(response.iter_bytes(chunk_size=1024 * 1024))
        with tarfile.open(fileobj=io.BufferedReader(raw), mode="r|gz") as tf:  # pyright: ignore[reportArgumentType]
            for member in tf:
                if not member.isfile() or not member.name.endswith(".db"):
                    continue
                src_file = tf.extractfile(member)
                if src_file is None:
                    continue
                db_path = dest_dir / Path(member.name).name
                logger.info(
                    "Extracting %s (%.2f GB) to %s...",
                    member.name,
                    member.size / 1e9,
                    db_path,
                )
                with src_file, db_path.open("wb") as out_f:
                    shutil.copyfileobj(src_file, out_f, length=4 * 1024 * 1024)
                break

    if db_path is None or not db_path.exists():
        raise RuntimeError(f"No .db file found inside {CHEMBL_SQLITE_URL}.")
    return db_path


@asset(group_name="ingest", compute_kind="python")
def chembl_targets_raw(
    context: AssetExecutionContext, iceberg: IcebergResource
) -> MaterializeResult[Any]:
    """ChEMBL UniProt-to-target mapping -> Bronze Iceberg.

    Produces: Iceberg table mapping ``uniprot_accession`` to ``chembl_target_id``.
    Depends on: ChEMBL FTP ``chembl_uniprot_mapping.txt`` and Iceberg.
    Lands at: ``bronze.chembl_targets`` in R2 Data Catalog.
    """
    with httpx.Client(timeout=60.0, follow_redirects=True) as client:
        logger.info("Downloading ChEMBL UniProt target mapping from %s...", CHEMBL_MAPPING_URL)
        response = client.get(CHEMBL_MAPPING_URL)
        response.raise_for_status()

    df = parse_chembl_uniprot_mapping(response.content)
    snapshot_id = iceberg.write_table(df, "chembl_targets", release=CHEMBL_VERSION)
    context.log.info(
        "Wrote %d ChEMBL target rows to %s.chembl_targets (snapshot %d)",
        df.height,
        iceberg.namespace,
        snapshot_id,
    )
    return MaterializeResult(
        metadata={
            "num_records": MetadataValue.int(df.height),
            "chembl_version": MetadataValue.text(CHEMBL_VERSION),
            "iceberg_table": MetadataValue.text(f"{iceberg.namespace}.chembl_targets"),
            "snapshot_id": MetadataValue.int(snapshot_id),
            "preview": MetadataValue.md(f"```\n{df.head(5)}\n```"),
        }
    )


@asset(group_name="ingest", compute_kind="python")
def chembl_bioactivity_raw(
    context: AssetExecutionContext, iceberg: IcebergResource
) -> MaterializeResult[Any]:
    """Filtered ChEMBL human single-protein pChEMBL bioactivities -> Bronze Iceberg.

    Produces: ~1.5M-3M-row Iceberg table of (chembl_id, uniprot_accession,
              standard_type, pchembl_value, standard_value, standard_units).
    Depends on: ChEMBL FTP ``chembl_37_sqlite.tar.gz`` and Iceberg.
    Lands at: ``bronze.chembl_bioactivity`` in R2 Data Catalog.
    """
    # 1. Stream-extract the SQLite DB to temp space, filter locally, then delete the DB.
    with tempfile.TemporaryDirectory(prefix="chembl_extract_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        with httpx.Client(timeout=1800.0) as client:
            db_path = _stream_extract_chembl_db(client, tmp_path)
        context.log.info("Filtering ChEMBL SQLite DB at %s...", db_path)
        df = filter_chembl_sqlite(db_path)

    # 2. Commit the compact filtered bioactivity table to Bronze Iceberg.
    snapshot_id = iceberg.write_table(df, "chembl_bioactivity", release=CHEMBL_VERSION)
    context.log.info(
        "Wrote %d ChEMBL bioactivity rows to %s.chembl_bioactivity (snapshot %d)",
        df.height,
        iceberg.namespace,
        snapshot_id,
    )
    return MaterializeResult(
        metadata={
            "num_records": MetadataValue.int(df.height),
            "chembl_version": MetadataValue.text(CHEMBL_VERSION),
            "iceberg_table": MetadataValue.text(f"{iceberg.namespace}.chembl_bioactivity"),
            "snapshot_id": MetadataValue.int(snapshot_id),
            "preview": MetadataValue.md(f"```\n{df.head(5)}\n```"),
        }
    )
