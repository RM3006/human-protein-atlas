"""Tests for the Phase 1 R2 Parquet serving adapter and MotherDuck toggle."""

import hashlib
import io
import json
from pathlib import Path
from typing import Any

import duckdb
import polars as pl
import pytest

from apps.ui import data


class _FakeBody:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload


class _FakeS3Client:
    def __init__(self, objects: dict[str, bytes]) -> None:
        self._objects = objects
        self.get_calls: list[str] = []

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        del Bucket
        self.get_calls.append(Key)
        return {"Body": _FakeBody(self._objects[Key])}


def _parquet_bytes(df: pl.DataFrame) -> bytes:
    buf = io.BytesIO()
    df.write_parquet(buf, compression="zstd")
    return buf.getvalue()


def test_download_serving_parquets_caches_by_sha256(tmp_path: Path) -> None:
    dim_bytes = _parquet_bytes(
        pl.DataFrame(
            {
                "uniprot_accession": ["P01308"],
                "gene_symbol": ["INS"],
                "protein_name": ["Insulin"],
                "sequence_length": [110],
                "sequence": ["MALWMRLLPL"],
                "pfam_id": ["PF00049"],
                "function_raw": ["Lowers glucose."],
                "function_friendly": ["Insulin manages blood sugar."],
                "tagline": ["blood sugar hormone"],
                "is_curated": [True],
                "protein_class": ["Secreted"],
                "subcellular_location": ["Secreted"],
                "family_group": ["Secreted"],
            }
        )
    )
    sha = hashlib.sha256(dim_bytes).hexdigest()
    manifest = {
        "version": "v2",
        "tables": {
            "dim_protein": {
                "table": "dim_protein",
                "key": "v2/dim_protein.parquet",
                "rows": 1,
                "bytes": len(dim_bytes),
                "sha256": sha,
            }
        },
    }
    client = _FakeS3Client(
        {
            "v2/manifest.json": json.dumps(manifest).encode("utf-8"),
            "v2/dim_protein.parquet": dim_bytes,
        }
    )

    # 1. First sync downloads both manifest and Parquet payload.
    data.download_serving_parquets(bucket="atlas-serving", cache_dir=tmp_path, s3_client=client)  # type: ignore[arg-type]
    assert client.get_calls == ["v2/manifest.json", "v2/dim_protein.parquet"]

    # 2. Second sync skips Parquet download when local SHA-256 matches manifest.
    client.get_calls.clear()
    data.download_serving_parquets(bucket="atlas-serving", cache_dir=tmp_path, s3_client=client)  # type: ignore[arg-type]
    assert client.get_calls == ["v2/manifest.json"]


def test_connect_local_parquet_enforces_memory_limit_and_queries(tmp_path: Path) -> None:
    df = pl.DataFrame(
        {"uniprot_accession": ["P01308"], "gene_symbol": ["INS"], "protein_name": ["Insulin"]}
    )
    df.write_parquet(tmp_path / "dim_protein.parquet", compression="zstd")

    conn = data.connect_local_parquet(tmp_path)
    try:
        mem_row = conn.execute(
            "SELECT value FROM duckdb_settings() WHERE name = 'memory_limit'"
        ).fetchone()
        assert mem_row is not None
        assert "MiB" in str(mem_row[0]) or "MB" in str(mem_row[0])
        hits = data.search_proteins(conn, "ins")
        assert hits == [
            {"uniprot_accession": "P01308", "gene_symbol": "INS", "protein_name": "Insulin"}
        ]
    finally:
        conn.close()


def test_connect_serving_respects_motherduck_toggle_and_rejects_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called_tokens: list[str] = []

    def _fake_md(token: str) -> duckdb.DuckDBPyConnection:
        called_tokens.append(token)
        return duckdb.connect(":memory:")

    monkeypatch.setattr(data, "connect_motherduck", _fake_md)
    secrets = {"DATA_BACKEND": "motherduck", "MOTHERDUCK_TOKEN": "md-secret"}
    conn = data.connect_serving(secrets.get)
    conn.close()
    assert called_tokens == ["md-secret"]

    with pytest.raises(ValueError, match="Unsupported DATA_BACKEND"):
        data.connect_serving({"DATA_BACKEND": "postgres"}.get)
