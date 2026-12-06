"""Performance and memory-headroom gate for Streamlit v2 serving queries.

Asserts:
1. Peak process RSS in a clean UI-only Python process stays strictly under 500 MB
   (50% headroom on Streamlit Cloud's 1 GB ceiling), unpolluted by pipeline-only
   imports (Dagster, Numba, UMAP, PyIceberg) loaded by earlier pytest modules.
2. Median serving query latency across all 4 pages stays strictly under 50 ms.
"""

import json
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import duckdb

from apps.ui import data

PEAK_RSS_BUDGET_MB: float = 500.0
MEDIAN_QUERY_BUDGET_MS: float = 50.0

_SUBPROCESS_RSS_SCRIPT = r"""
import ctypes, json, statistics, sys, time
from pathlib import Path
from apps.ui import data, enrichment, scoring

def rss_mb() -> float:
    if sys.platform == "win32":
        class PMC(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_ulong),
                ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]
        c = PMC()
        c.cb = ctypes.sizeof(PMC)
        k32 = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
        psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
        return float(c.PeakWorkingSetSize) / (1024.0 * 1024.0)
    import resource
    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    divisor = (1024.0 * 1024.0) if sys.platform == "darwin" else 1024.0
    return float(usage) / divisor

cache_dir = Path(sys.argv[1])
conn = data.connect_local_parquet(cache_dir)
data.fetch_workbench_summary(conn)
queries = (
    lambda: data.fetch_discovery_targets(conn, efo_id="EFO_0000305"),
    lambda: data.fetch_target_profile_v2(conn, "P00533"),
    lambda: data.fetch_target_disease_evidence(conn, "P00533"),
    lambda: data.fetch_target_drugs(conn, "P00533"),
    lambda: data.fetch_target_bioactivity(conn, "P00533", include_probes=False),
    lambda: data.fetch_target_tissues(conn, "P00533"),
    lambda: data.fetch_target_interactions_v2(conn, "P00533", physical_only=True),
    lambda: data.fetch_druggability_transfer(conn, clinical_status="Undrugged"),
    lambda: data.fetch_variant_benchmark(conn),
    lambda: data.fetch_release_diff(conn),
    lambda: data.fetch_llm_eval_summary(conn),
)
timings_ms = []
for fn in queries:
    t0 = time.perf_counter()
    fn()
    timings_ms.append((time.perf_counter() - t0) * 1000.0)
pts = data.fetch_atlas_points_v2(conn)
_ = enrichment.compute_cluster_enrichment(pts, pts[:50], field="family_group")
conn.close()
out = {
    "peak_rss_mb": round(rss_mb(), 2),
    "median_ms": round(statistics.median(timings_ms), 2),
}
print(json.dumps(out))
"""


def test_offline_20k_query_latency_under_50ms() -> None:
    """Exercise 20,000-protein in-process DuckDB discovery queries under 50 ms median."""
    conn = duckdb.connect(":memory:")
    conn.execute(f"SET memory_limit = '{data.DEFAULT_MEMORY_LIMIT}';")
    conn.execute(f"SET threads = {data.DEFAULT_THREADS};")

    # 1. Materialize a 20,000-protein synthetic discovery mart in-process.
    conn.execute(
        """
        CREATE TABLE dim_protein AS
        SELECT
            'P' || LPAD(CAST(i AS VARCHAR), 5, '0') AS uniprot_accession,
            'GENE' || CAST(i AS VARCHAR) AS gene_symbol,
            'Protein ' || CAST(i AS VARCHAR) AS protein_name,
            CAST(400 + (i % 800) AS BIGINT) AS sequence_length,
            'PF00001' AS pfam_id,
            'Function text.' AS function_raw,
            'Plasma membrane' AS subcellular_location,
            CASE WHEN i % 3 = 0 THEN 'liver' ELSE 'brain' END AS top_tissue
        FROM range(20000) t(i);

        CREATE TABLE mart_target_prioritization AS
        SELECT
            p.uniprot_accession,
            p.gene_symbol,
            p.protein_name,
            'Enzymes' AS family_group,
            'EFO_' || LPAD(CAST(i % 50 AS VARCHAR), 4, '0') AS efo_id,
            'Disease ' || CAST(i % 50 AS VARCHAR) AS disease_name,
            'cancer or benign tumor' AS therapeutic_area,
            ['cancer or benign tumor'] AS therapeutic_areas,
            CAST(0.15 + ((i % 80) / 100.0) AS DECIMAL(10, 6)) AS overall_score,
            CAST(0.10 + ((i % 70) / 100.0) AS DECIMAL(10, 6)) AS genetic_score,
            CAST(0.05 AS DECIMAL(10, 6)) AS somatic_score,
            CAST(0.0 AS DECIMAL(10, 6)) AS known_drug_score,
            CAST(0.0 AS DECIMAL(10, 6)) AS functional_score,
            CAST(0.0 AS DECIMAL(10, 6)) AS animal_model_score,
            CAST(0.0 AS DECIMAL(10, 6)) AS rna_score,
            CAST(0.1 AS DECIMAL(10, 6)) AS literature_score,
            CAST(0.1 AS DECIMAL(10, 6)) AS pathway_score,
            NULL::VARCHAR AS chembl_target_id,
            1 AS pdb_count,
            TRUE AS has_experimental_structure,
            0.55 AS loeuf_score,
            0.20 AS pli_score,
            25.0 AS max_tissue_ntpm,
            0.65 AS tissue_specificity_tau,
            p.top_tissue,
            FALSE AS is_vital_organ_top_tissue,
            'Plasma membrane' AS subcellular_compartment,
            'Predicted Tractable' AS sm_tractability_tier,
            'None' AS ab_tractability_tier,
            FALSE AS has_protac_tractability,
            FALSE AS has_other_clinical_modality,
            TRUE AS is_druggable_sm,
            FALSE AS is_druggable_ab,
            FALSE AS has_safety_liability,
            10 AS total_partners,
            3 AS total_diseases,
            0 AS total_drugs_any_phase,
            0 AS total_drugs_phase3plus,
            NULL::SMALLINT AS max_drug_phase,
            NULL::VARCHAR AS top_action_type,
            0.72 AS nearest_drugged_neighbor_sim
        FROM dim_protein p
        JOIN range(20000) r(i) ON p.uniprot_accession = 'P' || LPAD(CAST(i AS VARCHAR), 5, '0');
        """
    )

    timings_ms: list[float] = []
    for _ in range(5):
        t0 = time.perf_counter()
        rows, total = data.fetch_discovery_targets(conn, efo_id="EFO_0001")
        timings_ms.append((time.perf_counter() - t0) * 1000.0)
        assert total == 400
        assert len(rows) == 400

    conn.close()
    assert statistics.median(timings_ms) < MEDIAN_QUERY_BUDGET_MS


def test_real_serving_parquets_isolated_rss_and_latency_gate() -> None:
    """Measure real 4-page serving queries in a clean UI-only process (< 500 MB, < 50 ms)."""
    cache_dir = Path(tempfile.gettempdir()) / "atlas_serving_v2"
    if not (cache_dir / "mart_target_prioritization.parquet").is_file():
        return

    proc = subprocess.run(
        [sys.executable, "-c", _SUBPROCESS_RSS_SCRIPT, str(cache_dir)],
        capture_output=True,
        text=True,
        check=True,
    )
    metrics = json.loads(proc.stdout.strip())
    assert metrics["median_ms"] < MEDIAN_QUERY_BUDGET_MS, (
        f"Median query latency {metrics['median_ms']} ms >= 50 ms"
    )
    assert metrics["peak_rss_mb"] < PEAK_RSS_BUDGET_MB, (
        f"Isolated UI peak RSS {metrics['peak_rss_mb']} MB >= 500 MB"
    )
