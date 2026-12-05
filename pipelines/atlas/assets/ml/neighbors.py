"""Dagster asset: precomputed nearest-neighbor table from ESM-2 embeddings.

Replaces a live Qdrant ANN lookup with an offline exact top-k cosine-similarity
computation over fact_embedding, stored back in MotherDuck. At ~20k proteins, exact
brute-force is both fast enough to precompute once and more accurate than an
approximate index, and the UI then does a plain indexed SQL lookup instead of a
network call to a service that can go to sleep.

Produces: MotherDuck atlas.main.fact_protein_neighbor.
Depends on: fact_embedding (MotherDuck), written by the protein_embeddings asset.
"""

# Omit 'from __future__ import annotations' — same Dagster 1.13.7 annotation bug
# as embeddings.py: PEP 563 lazy strings break inspect.signature when context is
# the only parameter.

import os
import tempfile
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import polars as pl
from dagster import AssetExecutionContext, AssetKey, MaterializeResult, MetadataValue, asset
from numpy.typing import NDArray

NEIGHBOR_K = 20
DEFAULT_WHITEN_PCS = 3


def whiten_embeddings(
    embeddings: NDArray[np.float32],
    n_components: int = DEFAULT_WHITEN_PCS,
) -> NDArray[np.float32]:
    """Mean-center, remove top-k principal components (all-but-the-top), and L2-normalize."""
    # 1. Center embeddings in float64 for numerical stability during eigendecomposition.
    x = embeddings.astype(np.float64, copy=False)
    centered = x - x.mean(axis=0, keepdims=True)

    # 2. Project out top principal components that encode shared anisotropic background.
    n_rows, n_dims = centered.shape
    if n_components > 0 and n_rows > n_components + 1 and n_dims > n_components:
        cov = centered.T @ centered
        _, eigvecs = np.linalg.eigh(cov)
        top_pcs = eigvecs[:, -n_components:].T
        whitened = centered - (centered @ top_pcs.T) @ top_pcs
    else:
        whitened = centered

    # 3. L2-normalize row-wise with zero-norm protection and cast back to float32.
    norms = np.linalg.norm(whitened, axis=1, keepdims=True)
    normalized = whitened / np.maximum(norms, 1e-12)
    return normalized.astype(np.float32)


def top_k_neighbors(
    accessions: list[str],
    embeddings: NDArray[np.float32],
    k: int = NEIGHBOR_K,
    whiten_pcs: int = DEFAULT_WHITEN_PCS,
) -> pl.DataFrame:
    """Exact top-k cosine-similarity neighbors for every row, excluding itself.

    Applies mean-centering and all-but-the-top PCA whitening when ``whiten_pcs > 0``
    and the proteome batch has more than ``max(5, whiten_pcs + 1)`` rows.
    """
    k = min(k, len(accessions) - 1)
    # 1. Whiten proteome embeddings to remove ESM-2 anisotropy, or L2-normalize small inputs.
    if whiten_pcs > 0 and embeddings.shape[0] > max(5, whiten_pcs + 1):
        normalized = whiten_embeddings(embeddings, n_components=whiten_pcs)
    else:
        norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
        normalized = (embeddings / np.maximum(norms, 1e-12)).astype(np.float32)

    similarity = normalized @ normalized.T

    # 2. Extract exact top-k highest-similarity neighbors per protein excluding self.
    src: list[str] = []
    dst: list[str] = []
    sim: list[float] = []
    rank: list[int] = []
    for i, accession in enumerate(accessions):
        row = similarity[i]
        row[i] = -np.inf
        top_idx = np.argpartition(row, -k)[-k:]
        top_idx = top_idx[np.argsort(row[top_idx])[::-1]]
        for r, j in enumerate(top_idx, start=1):
            src.append(accession)
            dst.append(accessions[int(j)])
            sim.append(float(row[j]))
            rank.append(r)

    return pl.DataFrame(
        {
            "uniprot_accession": src,
            "neighbor_accession": dst,
            "similarity": sim,
            "rank": rank,
        },
        schema={
            "uniprot_accession": pl.Utf8,
            "neighbor_accession": pl.Utf8,
            "similarity": pl.Float32,
            "rank": pl.Int32,
        },
    )


def _compute_pfam_precision(
    df: pl.DataFrame,
    pfam_by_acc: dict[str, set[str]],
    threshold: float,
) -> tuple[float | None, int]:
    """Compute fraction of neighbor pairs above threshold that share at least one Pfam ID."""
    above = df.filter(pl.col("similarity") >= threshold)
    shared = 0
    evaluated = 0
    for src, dst in zip(
        above["uniprot_accession"].to_list(),
        above["neighbor_accession"].to_list(),
        strict=True,
    ):
        p_src = pfam_by_acc.get(src)
        p_dst = pfam_by_acc.get(dst)
        if not p_src or not p_dst:
            continue
        evaluated += 1
        if p_src & p_dst:
            shared += 1
    if evaluated == 0:
        return None, 0
    return shared / evaluated, evaluated


@asset(deps=[AssetKey("protein_embeddings")], group_name="ml", compute_kind="duckdb")
def protein_neighbors(context: AssetExecutionContext) -> MaterializeResult[Any]:
    """Top-20 whitened cosine-similarity neighbors for every protein in fact_embedding.

    Produces: fact_protein_neighbor in MotherDuck atlas.main.
    Depends on: fact_embedding (MotherDuck), written by protein_embeddings.
    Lands at: MotherDuck atlas.main.fact_protein_neighbor.
    """
    token = os.environ["MOTHERDUCK_TOKEN"]
    conn = duckdb.connect(f"md:atlas?motherduck_token={token}")

    # 1. Load ESM-2 embeddings deterministically from MotherDuck.
    rows = conn.execute(
        "SELECT uniprot_accession, embedding FROM fact_embedding ORDER BY uniprot_accession"
    ).fetchall()
    accessions: list[str] = [r[0] for r in rows]
    embeddings = np.array([r[1] for r in rows], dtype=np.float32)

    context.log.info(
        "Computing top-%d whitened neighbors (whiten_pcs=%d) for %d proteins...",
        NEIGHBOR_K,
        DEFAULT_WHITEN_PCS,
        len(accessions),
    )
    df = top_k_neighbors(accessions, embeddings, k=NEIGHBOR_K, whiten_pcs=DEFAULT_WHITEN_PCS)
    context.log.info("Computed %d neighbor rows", df.height)

    # 2. Compute similarity quantiles and Pfam precision diagnostics for threshold calibration.
    sims = df["similarity"].to_numpy()
    p10 = float(np.quantile(sims, 0.10))
    p50 = float(np.quantile(sims, 0.50))
    p90 = float(np.quantile(sims, 0.90))
    p99 = float(np.quantile(sims, 0.99))

    pfam_by_acc: dict[str, set[str]] = {}
    try:
        pfam_rows = conn.execute(
            "SELECT primary_accession, pfam_ids FROM atlas.bronze.uniprot "
            "WHERE pfam_ids IS NOT NULL"
        ).fetchall()
        for acc, pfams in pfam_rows:
            if pfams:
                pfam_by_acc[str(acc)] = {str(p) for p in pfams if p}
    except duckdb.Error:
        pfam_by_acc = {}

    prec_at_070, eval_at_070 = _compute_pfam_precision(df, pfam_by_acc, 0.70)
    for thresh in (0.55, 0.60, 0.65, 0.70, 0.75, 0.80):
        prec, n_eval = _compute_pfam_precision(df, pfam_by_acc, thresh)
        context.log.info(
            "Whitened similarity >= %.2f: n_eval=%d same_pfam_precision=%s",
            thresh,
            n_eval,
            f"{prec:.4f}" if prec is not None else "n/a",
        )

    # 3. Stage Parquet and replace MotherDuck fact_protein_neighbor atomically.
    _fd, _tmp = tempfile.mkstemp(suffix=".parquet")
    os.close(_fd)
    tmp_parquet = Path(_tmp)
    try:
        df.write_parquet(tmp_parquet)
        parquet_path = tmp_parquet.as_posix()
        conn.execute(
            f"CREATE OR REPLACE TABLE fact_protein_neighbor AS "
            f"SELECT * FROM read_parquet('{parquet_path}')"
        )
    finally:
        tmp_parquet.unlink(missing_ok=True)
    context.log.info(
        "Written %d rows to MotherDuck fact_protein_neighbor (p10=%.4f p50=%.4f p90=%.4f p99=%.4f)",
        df.height,
        p10,
        p50,
        p90,
        p99,
    )

    metadata: dict[str, Any] = {
        "num_proteins": MetadataValue.int(len(accessions)),
        "k": MetadataValue.int(NEIGHBOR_K),
        "whiten_pcs": MetadataValue.int(DEFAULT_WHITEN_PCS),
        "num_rows": MetadataValue.int(df.height),
        "p10_sim": MetadataValue.float(round(p10, 4)),
        "p50_sim": MetadataValue.float(round(p50, 4)),
        "p90_sim": MetadataValue.float(round(p90, 4)),
        "p99_sim": MetadataValue.float(round(p99, 4)),
        "same_pfam_eval_at_070": MetadataValue.int(eval_at_070),
    }
    if prec_at_070 is not None:
        metadata["same_pfam_precision_at_070"] = MetadataValue.float(round(prec_at_070, 4))

    return MaterializeResult(metadata=metadata)
