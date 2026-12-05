"""Value-checking tests for IcebergResource, Option A sync, dbt DAG, checks, and serving export."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import polars as pl
import pyarrow as pa
import pytest
from dagster import AssetKey

from atlas.assets.checks import (
    evaluate_mapping_coverage,
    evaluate_null_rate,
    evaluate_volume_and_duplicates,
)
from atlas.assets.warehouse.bronze_sync import (
    build_iceberg_export_statements,
    build_motherduck_load_statements,
)
from atlas.assets.warehouse.serving_export import build_export_manifest, export_table_to_parquet
from atlas.definitions import defs
from atlas.resources.iceberg import IcebergResource
from atlas.sensors import parse_latest_ot_release


class _FakeSnapshotSummary:
    def __init__(self, op: str, props: dict[str, str]) -> None:
        self.operation = type("_Op", (), {"value": op})()
        self.additional_properties = props


class _FakeSnapshot:
    def __init__(self, snapshot_id: int, props: dict[str, str]) -> None:
        self.snapshot_id = snapshot_id
        self.timestamp_ms = 1_700_000_000_000
        self.summary = _FakeSnapshotSummary("overwrite", props)


class _FakeSchemaUpdater:
    def __init__(self, table: "_FakeTable") -> None:
        self._table = table

    def __enter__(self) -> "_FakeSchemaUpdater":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def union_by_name(self, arrow_schema: pa.Schema) -> None:
        self._table.evolved_schemas.append(arrow_schema)


class _FakeScan:
    def __init__(self, arrow_table: pa.Table) -> None:
        self._arrow_table = arrow_table

    def to_arrow(self) -> pa.Table:
        return self._arrow_table


class _FakeTable:
    def __init__(self, schema: pa.Schema) -> None:
        self.schema = schema
        self.evolved_schemas: list[pa.Schema] = []
        self.writes: list[tuple[str, pa.Table, dict[str, str]]] = []
        self._snap: _FakeSnapshot | None = None
        self._data: pa.Table = pa.table({})

    def update_schema(self) -> _FakeSchemaUpdater:
        return _FakeSchemaUpdater(self)

    def overwrite(self, df: pa.Table, *, snapshot_properties: dict[str, str]) -> None:
        self.writes.append(("overwrite", df, snapshot_properties))
        self._data = df
        self._snap = _FakeSnapshot(101, snapshot_properties)

    def append(self, df: pa.Table, *, snapshot_properties: dict[str, str]) -> None:
        self.writes.append(("append", df, snapshot_properties))
        self._data = df
        self._snap = _FakeSnapshot(202, snapshot_properties)

    def current_snapshot(self) -> _FakeSnapshot | None:
        return self._snap

    def scan(self) -> _FakeScan:
        return _FakeScan(self._data)


class _FakeRestCatalog:
    def __init__(self) -> None:
        self.namespaces: set[str] = set()
        self.tables: dict[tuple[str, str], _FakeTable] = {}

    def list_namespaces(self) -> list[tuple[str]]:
        return [(ns,) for ns in sorted(self.namespaces)]

    def create_namespace(self, ns: str) -> None:
        self.namespaces.add(ns)

    def table_exists(self, ident: tuple[str, str]) -> bool:
        return ident in self.tables

    def create_table(self, ident: tuple[str, str], *, schema: pa.Schema) -> _FakeTable:
        tbl = _FakeTable(schema)
        self.tables[ident] = tbl
        return tbl

    def load_table(self, ident: tuple[str, str]) -> _FakeTable:
        return self.tables[ident]


def test_iceberg_resource_write_read_and_evolve(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_catalog = _FakeRestCatalog()

    def _make_catalog(**_kw: object) -> _FakeRestCatalog:
        return fake_catalog

    monkeypatch.setattr("atlas.resources.iceberg.RestCatalog", _make_catalog)
    resource = IcebergResource(
        catalog_uri="https://catalog.example/acct/bucket",
        warehouse="acct_bucket",
        token="tok",
    )

    df1 = pl.DataFrame({"uniprot_accession": ["P01308", "P04637"], "gene": ["INS", "TP53"]})
    snap1 = resource.write_table(df1, "uniprot", release="2026_01")
    assert snap1 == 101
    assert "bronze" in fake_catalog.namespaces

    # 1. Second write evolves schema and tags the new snapshot with release metadata.
    df2 = pl.DataFrame({"uniprot_accession": ["P01308"], "gene": ["INS"], "len": [110]})
    snap2 = resource.write_table(df2, "uniprot", release="2026_02", mode="append")
    assert snap2 == 202
    assert len(fake_catalog.tables[("bronze", "uniprot")].evolved_schemas) == 1

    back = resource.read_table("uniprot")
    assert back.height == 1
    assert back.item(0, "len") == 110
    meta = resource.current_snapshot("uniprot")
    assert meta is not None
    assert meta["snapshot_id"] == 202
    assert meta["summary"]["source_release"] == "2026_02"


def test_build_sync_statements_escapes_and_orders_sql(tmp_path: Path) -> None:
    parquet_file = tmp_path / "uniprot.parquet"
    export_stmts = build_iceberg_export_statements(
        catalog_uri="https://catalog.example/a",
        warehouse="acct_bucket",
        iceberg_token="tok'1",
        table_name="uniprot",
        output_parquet=parquet_file,
    )
    assert any("TOKEN 'tok''1'" in s for s in export_stmts)
    assert any("ATTACH 'acct_bucket' AS r2_bronze (TYPE ICEBERG" in s for s in export_stmts)
    assert "COPY (SELECT * FROM r2_bronze.bronze.uniprot)" in export_stmts[-1]

    load_stmts = build_motherduck_load_statements(
        table_name="uniprot",
        input_parquet=parquet_file,
        drop_existing_view=True,
    )
    assert "DROP VIEW IF EXISTS bronze.uniprot;" in load_stmts
    assert "CREATE OR REPLACE TABLE bronze.uniprot AS" in load_stmts[-1]

    load_stmts_table = build_motherduck_load_statements(
        table_name="uniprot",
        input_parquet=parquet_file,
        drop_existing_view=False,
    )
    assert all("DROP VIEW" not in s for s in load_stmts_table)


def test_export_table_to_parquet_sorts_and_hashes(tmp_path: Path) -> None:
    conn = duckdb.connect(":memory:")
    conn.execute("CREATE TABLE dim_protein (uniprot_accession VARCHAR, gene_symbol VARCHAR)")
    conn.execute("INSERT INTO dim_protein VALUES ('P04637', 'TP53'), ('P01308', 'INS')")

    out_file = tmp_path / "dim_protein.parquet"
    stats = export_table_to_parquet(conn, "dim_protein", "uniprot_accession", out_file)

    filtered_file = tmp_path / "dim_protein_filtered.parquet"
    filtered_stats = export_table_to_parquet(
        conn,
        "dim_protein",
        "uniprot_accession",
        filtered_file,
        where_sql="gene_symbol = 'INS'",
    )
    conn.close()

    assert stats["rows"] == 2
    assert stats["key"] == "v2/dim_protein.parquet"
    assert len(stats["sha256"]) == 64
    assert filtered_stats["rows"] == 1
    assert pl.read_parquet(filtered_file)["uniprot_accession"].to_list() == ["P01308"]

    exported = pl.read_parquet(out_file)
    assert exported["uniprot_accession"].to_list() == ["P01308", "P04637"]

    manifest = build_export_manifest([stats], built_at=datetime(2026, 12, 2, tzinfo=UTC))
    assert manifest["total_bytes"] == stats["bytes"]
    assert manifest["tables"]["dim_protein"]["rows"] == 2


def test_asset_check_evaluators_enforce_thresholds() -> None:
    ok_vol, meta_vol = evaluate_volume_and_duplicates(
        total_rows=20_000, distinct_keys=20_000, min_rows=19_000, max_rows=25_000
    )
    assert ok_vol is True
    assert meta_vol["duplicate_rows"] == 0

    bad_dup, meta_dup = evaluate_volume_and_duplicates(
        total_rows=20_000, distinct_keys=19_999, min_rows=19_000, max_rows=25_000
    )
    assert bad_dup is False
    assert meta_dup["duplicate_rows"] == 1

    ok_cov, cov = evaluate_mapping_coverage(mapped_rows=98, total_rows=100)
    assert ok_cov is True
    assert cov == 0.98
    assert evaluate_mapping_coverage(mapped_rows=97, total_rows=100)[0] is False

    assert evaluate_null_rate(null_rows=5, total_rows=100)[0] is True
    assert evaluate_null_rate(null_rows=6, total_rows=100)[0] is False


def test_parse_latest_ot_release_picks_newest_version() -> None:
    html = '<a href="25.09/">25.09/</a><a href="26.03/">26.03/</a><a href="25.12/">25.12/</a>'
    assert parse_latest_ot_release(html) == "26.03"
    assert parse_latest_ot_release("<html></html>") is None


def test_unified_dag_is_acyclic_and_wired_through_stg_uniprot() -> None:
    graph = defs.resolve_asset_graph()
    # 1. Verify ML and LLM assets read stg_uniprot rather than dim_protein (no cycle).
    emb_parents = graph.get(AssetKey("protein_embeddings")).parent_keys
    llm_parents = graph.get(AssetKey("protein_llm_rewrites")).parent_keys
    assert AssetKey("stg_uniprot") in emb_parents
    assert AssetKey("dim_protein") not in emb_parents
    assert AssetKey("stg_uniprot") in llm_parents
    assert AssetKey("dim_protein") not in llm_parents

    # 2. Verify dim_protein depends on stg_llm_rewrites -> protein_llm_rewrites.
    assert AssetKey("protein_llm_rewrites") in graph.get(AssetKey("stg_llm_rewrites")).parent_keys
    assert AssetKey("stg_llm_rewrites") in graph.get(AssetKey("dim_protein")).parent_keys

    # 3. Verify export_serving_marts sits downstream of Gold marts and ML outputs.
    export_parents: set[AssetKey] = set[Any](
        graph.get(AssetKey("export_serving_marts")).parent_keys
    )
    assert AssetKey("dim_protein") in export_parents
    assert AssetKey("protein_neighbors") in export_parents
    assert AssetKey("fact_target_safety") in export_parents
    assert AssetKey("mart_release_diff") in export_parents
