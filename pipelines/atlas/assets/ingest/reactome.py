"""Reactome pathway membership ingest -> Bronze Iceberg.

Downloads ``UniProt2Reactome_All_Levels.txt``, filters to human
(``Homo sapiens``), deduplicates ``(uniprot_accession, reactome_id)`` pairs,
and writes ``bronze.reactome``.
"""

import io
from datetime import UTC, datetime
from typing import Any

import httpx
import polars as pl
from dagster import AssetExecutionContext, MaterializeResult, MetadataValue, asset

from atlas.logging import logger
from atlas.resources.iceberg import IcebergResource

REACTOME_URL = "https://reactome.org/download/current/UniProt2Reactome_All_Levels.txt"
REACTOME_RELATIONS_URL = "https://reactome.org/download/current/ReactomePathwaysRelation.txt"
REACTOME_PATHWAYS_URL = "https://reactome.org/download/current/ReactomePathways.txt"
_COLUMNS = [
    "uniprot_accession",
    "reactome_id",
    "reactome_url",
    "pathway_name",
    "evidence_code",
    "species",
]

RAW_SCHEMA: dict[str, pl.DataType] = {
    "uniprot_accession": pl.String(),
    "reactome_id": pl.String(),
    "pathway_name": pl.String(),
    "evidence_code": pl.String(),
    "top_level_reactome_id": pl.String(),
    "top_level_pathway_name": pl.String(),
}


def resolve_top_level_pathways(
    relations_bytes: bytes, pathways_bytes: bytes
) -> dict[str, tuple[str, str]]:
    """Map every human Reactome pathway ID to its deterministic canonical root pathway."""
    # 1. Index human R-HSA pathway names from ReactomePathways.txt.
    pathway_names: dict[str, str] = {}
    for line in pathways_bytes.decode("utf-8", errors="replace").splitlines():
        parts = line.rstrip("\r\n").split("\t")
        if len(parts) < 3:
            continue
        pid, name, species = parts[0].strip(), parts[1].strip(), parts[2].strip()
        if pid.startswith("R-HSA-") and species == "Homo sapiens":
            pathway_names[pid] = name

    # 2. Build child-to-parents adjacency for human R-HSA hierarchy relations.
    parents_by_child: dict[str, list[str]] = {}
    all_ids: set[str] = set(pathway_names.keys())
    for line in relations_bytes.decode("utf-8", errors="replace").splitlines():
        parts = line.rstrip("\r\n").split("\t")
        if len(parts) < 2:
            continue
        parent_id, child_id = parts[0].strip(), parts[1].strip()
        if not (parent_id.startswith("R-HSA-") and child_id.startswith("R-HSA-")):
            continue
        parents_by_child.setdefault(child_id, []).append(parent_id)
        all_ids.add(parent_id)
        all_ids.add(child_id)

    # 3. Walk upward with cycle protection to select the lexicographically smallest root ID.
    resolved: dict[str, tuple[str, str]] = {}
    for pid in all_ids:
        roots: set[str] = set()
        visited: set[str] = set()
        stack: list[str] = [pid]
        while stack:
            curr = stack.pop()
            if curr in visited:
                continue
            visited.add(curr)
            parents = parents_by_child.get(curr)
            if not parents:
                roots.add(curr)
            else:
                stack.extend(parents)
        if not roots:
            roots.add(pid)
        named_roots = [r for r in roots if r in pathway_names]
        chosen_root = sorted(named_roots or list(roots))[0]
        resolved[pid] = (chosen_root, pathway_names.get(chosen_root, chosen_root))

    return resolved


def parse_reactome_tsv(
    content: bytes,
    top_level_map: dict[str, tuple[str, str]] | None = None,
) -> pl.DataFrame:
    """Parse Reactome UniProt2Reactome_All_Levels.txt bytes for human pathways."""
    # 1. Read the 6-column headerless Reactome mapping file.
    raw = pl.read_csv(
        io.BytesIO(content),
        separator="\t",
        has_header=False,
        new_columns=_COLUMNS,
        null_values=["", "NA"],
        infer_schema_length=0,
    )

    # 2. Filter to Homo sapiens rows and deduplicate across evidence codes.
    human = raw.filter(
        (pl.col("species") == "Homo sapiens")
        & pl.col("uniprot_accession").is_not_null()
        & pl.col("reactome_id").is_not_null()
        & pl.col("pathway_name").is_not_null()
    )
    if human.is_empty():
        raise RuntimeError("Reactome mapping contained zero Homo sapiens rows.")

    deduped = human.select(
        ["uniprot_accession", "reactome_id", "pathway_name", "evidence_code"]
    ).unique(subset=["uniprot_accession", "reactome_id"], keep="first", maintain_order=True)

    # 3. Attach canonical top-level pathway IDs and names when hierarchy lookup is supplied.
    lookup = top_level_map or {}
    reactome_ids = deduped["reactome_id"].to_list()
    top_ids = [lookup[rid][0] if rid in lookup else None for rid in reactome_ids]
    top_names = [lookup[rid][1] if rid in lookup else None for rid in reactome_ids]

    return deduped.with_columns(
        pl.Series("top_level_reactome_id", top_ids, dtype=pl.String()),
        pl.Series("top_level_pathway_name", top_names, dtype=pl.String()),
    ).cast(RAW_SCHEMA)  # pyright: ignore[reportArgumentType]


@asset(group_name="ingest", compute_kind="python")
def reactome_pathways_raw(
    context: AssetExecutionContext, iceberg: IcebergResource
) -> MaterializeResult[Any]:
    """Human Reactome pathway memberships -> Bronze Iceberg.

    Produces: Iceberg table of (uniprot_accession, reactome_id, pathway_name,
              evidence_code, top_level_reactome_id, top_level_pathway_name).
    Depends on: Reactome UniProt mapping, relations, and pathway lists plus Iceberg.
    Lands at: ``bronze.reactome`` in R2 Data Catalog.
    """
    # 1. Fetch Reactome mapping plus hierarchy files and resolve release tag.
    with httpx.Client(timeout=180.0, follow_redirects=True) as client:
        logger.info("Downloading Reactome UniProt mappings from %s...", REACTOME_URL)
        response = client.get(REACTOME_URL)
        response.raise_for_status()
        release_tag = response.headers.get("last-modified") or datetime.now(UTC).strftime("%Y_%m")

        logger.info("Downloading Reactome hierarchy relations from %s...", REACTOME_RELATIONS_URL)
        relations_resp = client.get(REACTOME_RELATIONS_URL)
        relations_resp.raise_for_status()

        logger.info("Downloading Reactome pathway names from %s...", REACTOME_PATHWAYS_URL)
        pathways_resp = client.get(REACTOME_PATHWAYS_URL)
        pathways_resp.raise_for_status()

    # 2. Resolve top-level roots, parse human rows, and commit Bronze Iceberg snapshot.
    top_level_map = resolve_top_level_pathways(relations_resp.content, pathways_resp.content)
    df = parse_reactome_tsv(response.content, top_level_map=top_level_map)
    snapshot_id = iceberg.write_table(df, "reactome", release=release_tag)
    context.log.info(
        "Wrote %d Reactome pathway rows to %s.reactome (snapshot %d)",
        df.height,
        iceberg.namespace,
        snapshot_id,
    )
    return MaterializeResult(
        metadata={
            "num_records": MetadataValue.int(df.height),
            "reactome_release": MetadataValue.text(release_tag),
            "iceberg_table": MetadataValue.text(f"{iceberg.namespace}.reactome"),
            "snapshot_id": MetadataValue.int(snapshot_id),
            "preview": MetadataValue.md(f"```\n{df.head(5)}\n```"),
        }
    )
