"""Data access for the Streamlit app: R2 Parquet + in-process DuckDB or MotherDuck dev toggle.

The Streamlit app calls these functions directly (no API tier). By default,
``connect_serving`` downloads pre-sorted Gold Parquet files from Cloudflare R2
(``atlas-serving/v2/``) into a local cache once per TTL window and initializes
an in-process DuckDB connection capped at 400 MB RAM. Setting
``DATA_BACKEND=motherduck`` switches to MotherDuck for local warehouse debugging.

Every query executes on a per-call ``conn.cursor()`` so concurrent Streamlit
sessions stay thread-safe without a global query lock.
"""

import hashlib
import json
import tempfile
from collections.abc import Callable
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any

import boto3
import duckdb
from botocore.config import Config

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

SERVING_PREFIX = "v2"
DEFAULT_SERVING_BUCKET = "atlas-serving"
DEFAULT_MEMORY_LIMIT = "400MB"
DEFAULT_THREADS = 2

_LIST_FIELDS = ("top_interaction_partners", "top_diseases", "approved_drugs")


def connect_motherduck(token: str) -> duckdb.DuckDBPyConnection:
    """Open a MotherDuck connection to the ``atlas`` database."""
    return duckdb.connect(f"md:atlas?motherduck_token={token}")


def _r2_s3_client(account_id: str, access_key_id: str, secret_access_key: str) -> "S3Client":
    # 1. Build a standard R2 S3 client for downloading serving Parquet artifacts.
    return boto3.client(  # pyright: ignore[reportUnknownMemberType]
        "s3",
        endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=access_key_id,
        aws_secret_access_key=secret_access_key,
        region_name="auto",
        config=Config(retries={"max_attempts": 5, "mode": "standard"}),
    )


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def download_serving_parquets(
    *,
    bucket: str,
    cache_dir: Path,
    s3_client: "S3Client | None" = None,
    account_id: str | None = None,
    access_key_id: str | None = None,
    secret_access_key: str | None = None,
    prefix: str = SERVING_PREFIX,
) -> Path:
    """Download ``manifest.json`` and serving Parquet files from R2 to ``cache_dir``."""
    client = s3_client
    if client is None:
        if not (account_id and access_key_id and secret_access_key):
            raise ValueError(
                "CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_R2_ACCESS_KEY_ID, and "
                "CLOUDFLARE_R2_SECRET_ACCESS_KEY are required for R2 Parquet serving."
            )
        client = _r2_s3_client(account_id, access_key_id, secret_access_key)

    cache_dir.mkdir(parents=True, exist_ok=True)
    # 1. Fetch manifest.json to discover active serving tables and SHA-256 checksums.
    manifest_obj = client.get_object(Bucket=bucket, Key=f"{prefix}/manifest.json")
    manifest: dict[str, Any] = json.loads(manifest_obj["Body"].read().decode("utf-8"))
    (cache_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    # 2. Download each Parquet table if missing or if its local SHA-256 differs.
    tables: dict[str, dict[str, Any]] = manifest.get("tables", {})
    for table_name, meta in tables.items():
        local_file = cache_dir / f"{table_name}.parquet"
        expected_sha = meta.get("sha256")
        if local_file.exists() and expected_sha and _file_sha256(local_file) == expected_sha:
            continue
        obj = client.get_object(Bucket=bucket, Key=str(meta["key"]))
        local_file.write_bytes(obj["Body"].read())

    return cache_dir


def connect_local_parquet(
    cache_dir: Path,
    *,
    memory_limit: str = DEFAULT_MEMORY_LIMIT,
    threads: int = DEFAULT_THREADS,
) -> duckdb.DuckDBPyConnection:
    """Open an in-process DuckDB session over cached Parquet files with RAM cap."""
    conn = duckdb.connect(":memory:")
    # 1. Enforce strict memory and thread limits for Streamlit Cloud headroom.
    conn.execute(f"SET memory_limit = '{memory_limit}';")
    conn.execute(f"SET threads = {threads};")

    # 2. Expose each cached Parquet file as a relation matching the MotherDuck table names.
    parquet_files = sorted(cache_dir.glob("*.parquet"))
    if not parquet_files:
        raise FileNotFoundError(f"No serving Parquet files found in {cache_dir}")
    for parquet_path in parquet_files:
        escaped_path = parquet_path.as_posix().replace("'", "''")
        conn.execute(
            f"CREATE OR REPLACE VIEW {parquet_path.stem} AS "
            f"SELECT * FROM read_parquet('{escaped_path}')"
        )
    return conn


def connect_serving(
    secret_lookup: Callable[[str], str | None],
    *,
    cache_dir: Path | None = None,
) -> duckdb.DuckDBPyConnection:
    """Connect to the configured data backend (``r2_parquet`` default or ``motherduck``)."""
    backend = (secret_lookup("DATA_BACKEND") or "r2_parquet").strip().lower()
    # 1. Honor the MotherDuck dev toggle when explicitly requested.
    if backend == "motherduck":
        token = secret_lookup("MOTHERDUCK_TOKEN")
        if not token:
            raise ValueError("MOTHERDUCK_TOKEN is required when DATA_BACKEND=motherduck.")
        return connect_motherduck(token)

    # 2. Download Gold Parquet snapshots from R2 and mount them in local DuckDB.
    if backend == "r2_parquet":
        target_dir = cache_dir or (Path(tempfile.gettempdir()) / "atlas_serving_v2")
        download_serving_parquets(
            bucket=secret_lookup("ATLAS_SERVING_BUCKET") or DEFAULT_SERVING_BUCKET,
            cache_dir=target_dir,
            account_id=secret_lookup("CLOUDFLARE_ACCOUNT_ID"),
            access_key_id=secret_lookup("CLOUDFLARE_R2_ACCESS_KEY_ID"),
            secret_access_key=secret_lookup("CLOUDFLARE_R2_SECRET_ACCESS_KEY"),
        )
        return connect_local_parquet(target_dir)

    raise ValueError(
        f"Unsupported DATA_BACKEND: {backend!r} (expected 'r2_parquet' or 'motherduck')."
    )


@contextmanager
def _query_cursor(conn: duckdb.DuckDBPyConnection) -> Any:
    """Yield a thread-safe per-query DuckDB cursor and close it afterward."""
    cursor = conn.cursor()
    try:
        yield cursor
    finally:
        cursor.close()


STORY_CARD_SQL = """
SELECT
    p.uniprot_accession,
    p.gene_symbol,
    p.protein_name,
    p.sequence_length,
    p.sequence,
    p.pfam_id,
    p.function_raw,
    p.function_friendly,
    p.tagline,
    p.is_curated,
    p.protein_class,
    p.subcellular_location,
    p.family_group,
    p.tissue_specificity,
    p.tissue_distribution,
    (
        SELECT LIST({
            'accession': dp.uniprot_accession,
            'gene_symbol': dp.gene_symbol,
            'protein_name': dp.protein_name,
            'combined_score': ROUND(partner.combined_score / 1000.0, 3)
        })
        FROM (
            SELECT
                CASE
                    WHEN i.uniprot_a = p.uniprot_accession THEN i.uniprot_b
                    ELSE i.uniprot_a
                END AS partner_accession,
                i.combined_score
            FROM fact_interaction i
            WHERE i.uniprot_a = p.uniprot_accession
               OR i.uniprot_b = p.uniprot_accession
            ORDER BY i.combined_score DESC
            LIMIT 20
        ) partner
        JOIN dim_protein dp ON dp.uniprot_accession = partner.partner_accession
    ) AS top_interaction_partners,
    (
        SELECT LIST({
            'efo_id': pd.efo_id,
            'disease_name': d.disease_name,
            'overall_score': ROUND(pd.overall_score, 3)
        })
        FROM (
            SELECT efo_id, overall_score
            FROM fact_protein_disease
            WHERE uniprot_accession = p.uniprot_accession
            ORDER BY overall_score DESC
            LIMIT 5
        ) pd
        JOIN dim_disease d ON pd.efo_id = d.efo_id
    ) AS top_diseases,
    (
        SELECT LIST({
            'chembl_id': drug.chembl_id,
            'drug_name': drug.drug_name,
            'max_phase': drug.max_phase
        })
        FROM (
            SELECT DISTINCT dr.chembl_id, dr.drug_name, dr.max_phase
            FROM fact_drug_target_disease fdt
            JOIN dim_drug dr ON fdt.chembl_id = dr.chembl_id
            WHERE fdt.uniprot_accession = p.uniprot_accession
              AND dr.max_phase >= 3
            ORDER BY dr.max_phase DESC
            LIMIT 5
        ) drug
    ) AS approved_drugs
FROM dim_protein p
WHERE p.uniprot_accession = ?
"""

SEARCH_SQL = """
SELECT uniprot_accession, gene_symbol, protein_name
FROM dim_protein
WHERE gene_symbol ILIKE ? OR protein_name ILIKE ? OR uniprot_accession ILIKE ?
ORDER BY
    CASE WHEN gene_symbol ILIKE ? OR uniprot_accession ILIKE ? OR protein_name ILIKE ?
         THEN 0 ELSE 1 END,
    length(COALESCE(protein_name, ''))
LIMIT 20
"""

ATLAS_SQL = """
SELECT
    p.uniprot_accession,
    p.gene_symbol,
    p.family_group,
    e.umap_x,
    e.umap_y,
    COALESCE(pd.disease_count, 0) AS disease_count,
    COALESCE(dc.drug_count, 0) AS drug_count
FROM dim_protein p
JOIN fact_embedding e ON p.uniprot_accession = e.uniprot_accession
LEFT JOIN (
    SELECT uniprot_accession, COUNT(*) AS disease_count
    FROM fact_protein_disease
    GROUP BY uniprot_accession
) pd ON pd.uniprot_accession = p.uniprot_accession
LEFT JOIN (
    SELECT fdt.uniprot_accession, COUNT(DISTINCT fdt.chembl_id) AS drug_count
    FROM fact_drug_target_disease fdt
    JOIN dim_drug d ON fdt.chembl_id = d.chembl_id
    WHERE d.max_phase >= 3
    GROUP BY fdt.uniprot_accession
) dc ON dc.uniprot_accession = p.uniprot_accession
"""


def _floatify_scores(card: dict[str, Any]) -> None:
    """Coerce NUMERIC disease scores (DuckDB returns Decimal) to plain floats in place."""
    for disease in card["top_diseases"]:
        score = disease.get("overall_score")
        if isinstance(score, Decimal):
            disease["overall_score"] = float(score)


def fetch_story_card(conn: duckdb.DuckDBPyConnection, accession: str) -> dict[str, Any] | None:
    """Return the full story-card row for an accession, or None if it does not exist."""
    with _query_cursor(conn) as cursor:
        res = cursor.execute(STORY_CARD_SQL, [accession])
        columns = [desc[0] for desc in res.description]
        row = res.fetchone()
    if row is None:
        return None
    card: dict[str, Any] = dict(zip(columns, row, strict=True))
    # LIST aggregates over zero rows return NULL, not []; normalize so the UI iterates
    # uniformly (insulin's approved_drugs is the canonical empty case).
    for field in _LIST_FIELDS:
        if card.get(field) is None:
            card[field] = []
    _floatify_scores(card)
    return card


def search_proteins(conn: duckdb.DuckDBPyConnection, query: str) -> list[dict[str, Any]]:
    """Search proteins by gene symbol, name, or accession; prefix matches rank first."""
    contains = f"%{query}%"
    prefix = f"{query}%"
    with _query_cursor(conn) as cursor:
        rows = cursor.execute(
            SEARCH_SQL, [contains, contains, contains, prefix, prefix, prefix]
        ).fetchall()
    return [{"uniprot_accession": r[0], "gene_symbol": r[1], "protein_name": r[2]} for r in rows]


def list_proteins(conn: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    """Return (accession, gene_symbol, protein_name) for every protein (search dropdown)."""
    with _query_cursor(conn) as cursor:
        rows = cursor.execute(
            "SELECT uniprot_accession, gene_symbol, protein_name FROM dim_protein"
        ).fetchall()
    return [{"uniprot_accession": r[0], "gene_symbol": r[1], "protein_name": r[2]} for r in rows]


def fetch_atlas(conn: duckdb.DuckDBPyConnection) -> dict[str, list[Any]]:
    """Return every UMAP point as parallel columnar arrays for the scatter plot."""
    with _query_cursor(conn) as cursor:
        rows = cursor.execute(ATLAS_SQL).fetchall()
    return {
        "accession": [r[0] for r in rows],
        "gene_symbol": [r[1] for r in rows],
        "family_group": [r[2] for r in rows],
        "umap_x": [r[3] for r in rows],
        "umap_y": [r[4] for r in rows],
        "disease_count": [r[5] for r in rows],
        "drug_count": [r[6] for r in rows],
    }


COMPOSITION_SQL = """
SELECT
    c.amino_acid_code,
    aa.name,
    aa.three_letter_code,
    aa.category,
    aa.produced_by_body,
    aa.description,
    aa.deficiency_note,
    c."count",
    c.pct_of_sequence
FROM fact_protein_aa_composition c
JOIN seed_amino_acids aa ON c.amino_acid_code = aa.amino_acid_code
WHERE c.uniprot_accession = ?
ORDER BY c.pct_of_sequence DESC
"""


def fetch_composition(conn: duckdb.DuckDBPyConnection, accession: str) -> list[dict[str, Any]]:
    """Return the 20-row amino-acid composition for a protein, richest first."""
    with _query_cursor(conn) as cursor:
        rows = cursor.execute(COMPOSITION_SQL, [accession]).fetchall()
    return [
        {
            "amino_acid_code": r[0],
            "name": r[1],
            "three_letter_code": r[2],
            "category": r[3],
            "produced_by_body": r[4],
            "description": r[5],
            "deficiency_note": r[6],
            "count": r[7],
            "pct_of_sequence": r[8],
        }
        for r in rows
    ]


def fetch_sequence_lengths(
    conn: duckdb.DuckDBPyConnection, accessions: list[str]
) -> dict[str, int]:
    """Return {accession: sequence_length} for the given accessions.

    Used for the "Sequence neighborhood" list, whose rows come from
    fact_protein_neighbor (no sequence_length there) and need a small batched lookup.
    """
    if not accessions:
        return {}
    placeholders = ", ".join("?" for _ in accessions)
    with _query_cursor(conn) as cursor:
        rows = cursor.execute(
            f"SELECT uniprot_accession, sequence_length FROM dim_protein "
            f"WHERE uniprot_accession IN ({placeholders})",
            accessions,
        ).fetchall()
    return {r[0]: r[1] for r in rows}


NEIGHBORS_SQL = """
SELECT dp.uniprot_accession, dp.gene_symbol, dp.protein_name, n.similarity
FROM fact_protein_neighbor n
JOIN dim_protein dp ON dp.uniprot_accession = n.neighbor_accession
WHERE n.uniprot_accession = ?
ORDER BY n.rank
LIMIT ?
"""


def find_neighbors(
    conn: duckdb.DuckDBPyConnection, accession: str, k: int = 10
) -> list[dict[str, Any]]:
    """Return up to k nearest proteins by ESM-2 cosine similarity, excluding self.

    Reads the precomputed fact_protein_neighbor table (top-20 per protein, written by
    the protein_neighbors Dagster asset) instead of a live vector-search call.
    """
    with _query_cursor(conn) as cursor:
        rows = cursor.execute(NEIGHBORS_SQL, [accession, k]).fetchall()
    return [
        {
            "accession": r[0],
            "gene_symbol": r[1],
            "protein_name": r[2],
            "similarity": round(r[3], 3),
        }
        for r in rows
    ]
