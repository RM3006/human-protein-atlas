"""Generate zero-row Bronze and ML Parquet stubs for offline CI.

Run once whenever a source schema changes:
    uv run python models/fixtures/build_bronze_stubs.py
Commit the generated .parquet files alongside this script.
"""

from pathlib import Path

import polars as pl

ROOT = Path(__file__).parent / "bronze"


def write(df: pl.DataFrame, *parts: str) -> None:
    path = ROOT.joinpath(*parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.write_parquet(path, compression="zstd")
    print(f"wrote {path.relative_to(ROOT.parent.parent)} ({df.height} rows)")


# --- UniProt ---
write(
    pl.DataFrame(
        schema={
            "primary_accession": pl.String,
            "secondary_accessions": pl.List(pl.String),
            "gene_symbol": pl.String,
            "protein_name": pl.String,
            "sequence_length": pl.Int64,
            "sequence": pl.String,
            "function_raw": pl.String,
            "keywords": pl.List(pl.String),
            "pfam_ids": pl.List(pl.String),
            "ensembl_gene_ids": pl.List(pl.String),
            "string_ids": pl.List(pl.String),
            "pdb_count": pl.Int32,
        }
    ),
    "uniprot/v2026_01/uniprot_human_reviewed_raw.parquet",
)

# --- STRING ---
write(
    pl.DataFrame(
        schema={
            "uniprot_a": pl.String,
            "uniprot_b": pl.String,
            "combined_score": pl.Int32,
            "physical_score": pl.Int32,
            "is_physical_interaction": pl.Boolean,
        }
    ),
    "string/v12.0/string_interactions.parquet",
)

# --- HPA summary + tissue consensus ---
write(
    pl.DataFrame(
        schema={
            "uniprot_accession": pl.String,
            "gene_symbol": pl.String,
            "protein_class": pl.String,
            "rna_tissue_specificity": pl.String,
            "rna_tissue_distribution": pl.String,
            "subcellular_location": pl.String,
            "disease_involvement": pl.String,
        }
    ),
    "hpa/v24/hpa_proteome.parquet",
)

write(
    pl.DataFrame(
        schema={
            "ensembl_gene_id": pl.String,
            "gene_symbol": pl.String,
            "tissue_name": pl.String,
            "ntpm": pl.Float64,
        }
    ),
    "hpa/v24/hpa_tissue_consensus.parquet",
)

# --- gnomAD ---
write(
    pl.DataFrame(
        schema={
            "ensembl_gene_id": pl.String,
            "gene_symbol": pl.String,
            "transcript_id": pl.String,
            "is_canonical": pl.Boolean,
            "is_mane_select": pl.Boolean,
            "loeuf_score": pl.Float64,
            "pli_score": pl.Float64,
            "mis_z_score": pl.Float64,
        }
    ),
    "gnomad/v4.1/gnomad_constraint.parquet",
)

# --- Reactome ---
write(
    pl.DataFrame(
        schema={
            "uniprot_accession": pl.String,
            "reactome_id": pl.String,
            "pathway_name": pl.String,
            "evidence_code": pl.String,
            "top_level_reactome_id": pl.String,
            "top_level_pathway_name": pl.String,
        }
    ),
    "reactome/reactome_pathways.parquet",
)

# --- ClinVar ---
write(
    pl.DataFrame(
        schema={
            "variation_id": pl.Int64,
            "rs_id": pl.String,
            "uniprot_accession": pl.String,
            "protein_pos": pl.Int32,
            "ref_aa": pl.String,
            "alt_aa": pl.String,
            "clinical_label": pl.String,
            "clinical_significance_raw": pl.String,
            "review_stars": pl.Int8,
            "review_status": pl.String,
            "phenotype_list": pl.String,
            "refseq_transcript": pl.String,
            "hgvs_p": pl.String,
            "mapping_source": pl.String,
        }
    ),
    "clinvar/clinvar_variants.parquet",
)

# --- ChEMBL ---
write(
    pl.DataFrame(
        schema={
            "uniprot_accession": pl.String,
            "chembl_target_id": pl.String,
            "target_name": pl.String,
            "target_type": pl.String,
        }
    ),
    "chembl/v37/chembl_targets.parquet",
)

write(
    pl.DataFrame(
        schema={
            "chembl_id": pl.String,
            "uniprot_accession": pl.String,
            "chembl_target_id": pl.String,
            "standard_type": pl.String,
            "assay_type": pl.String,
            "confidence_score": pl.Int16,
            "pchembl_value": pl.Float64,
            "standard_value": pl.Float64,
            "standard_units": pl.String,
        }
    ),
    "chembl/v37/chembl_bioactivity.parquet",
)

# --- Open Targets ---
write(
    pl.DataFrame(
        schema={
            "targetId": pl.String,
            "diseaseId": pl.String,
            "associationScore": pl.Float64,
        }
    ),
    "opentargets/v26.03/ot_associations.parquet",
)

write(
    pl.DataFrame(
        schema={
            "diseaseId": pl.String,
            "targetId": pl.String,
            "aggregationValue": pl.String,
            "associationScore": pl.Float64,
            "evidenceCount": pl.Int64,
        }
    ),
    "opentargets/v26.03/ot_associations_datasource.parquet",
)

write(
    pl.DataFrame(
        schema={
            "id": pl.String,
            "name": pl.String,
            "parents": pl.List(pl.String),
            "therapeuticAreas": pl.List(pl.String),
            "ontology": pl.Struct({"isTherapeuticArea": pl.Boolean}),
        }
    ),
    "opentargets/v26.03/ot_diseases.parquet",
)

write(
    pl.DataFrame(
        schema={
            "id": pl.String,
            "approvedSymbol": pl.String,
            "approvedName": pl.String,
            "proteinIds": pl.List(pl.Struct({"source": pl.String, "id": pl.String})),
            "tractability": pl.List(
                pl.Struct({"modality": pl.String, "id": pl.String, "value": pl.Boolean})
            ),
            "safetyLiabilities": pl.List(
                pl.Struct(
                    {
                        "event": pl.String,
                        "eventId": pl.String,
                        "effects": pl.List(
                            pl.Struct({"direction": pl.String, "dosing": pl.String})
                        ),
                        "biosamples": pl.List(
                            pl.Struct(
                                {
                                    "tissueLabel": pl.String,
                                    "tissueId": pl.String,
                                    "cellLabel": pl.String,
                                    "cellFormat": pl.String,
                                    "cellId": pl.String,
                                }
                            )
                        ),
                        "datasource": pl.String,
                    }
                )
            ),
        }
    ),
    "opentargets/v26.03/ot_targets.parquet",
)

write(
    pl.DataFrame(
        schema={
            "drugId": pl.String,
            "targetId": pl.String,
            "diseases": pl.List(pl.Struct({"diseaseId": pl.String})),
            "maxClinicalStage": pl.String,
        }
    ),
    "opentargets/v26.03/ot_drugs.parquet",
)

write(
    pl.DataFrame(
        schema={
            "id": pl.String,
            "name": pl.String,
            "drugType": pl.String,
            "hasBeenWithdrawn": pl.Boolean,
            "blackBoxWarning": pl.Boolean,
        }
    ),
    "opentargets/v26.03/ot_drug_molecules.parquet",
)

write(
    pl.DataFrame(
        schema={
            "actionType": pl.String,
            "mechanismOfAction": pl.String,
            "chemblIds": pl.List(pl.String),
            "targets": pl.List(pl.String),
        }
    ),
    "opentargets/v26.03/ot_drug_moa.parquet",
)

write(
    pl.DataFrame(
        schema={
            "release_version": pl.String,
            "targetId": pl.String,
            "diseaseId": pl.String,
            "overall_score": pl.Float64,
        }
    ),
    "opentargets/history/ot_associations_history.parquet",
)

write(
    pl.DataFrame(
        schema={
            "release_version": pl.String,
            "schema_epoch": pl.String,
            "drugId": pl.String,
            "targetId": pl.String,
            "max_phase": pl.Int16,
        }
    ),
    "opentargets/history/ot_drug_phase_history.parquet",
)

# --- LLM rewrites ---
write(
    pl.DataFrame(
        schema={
            "uniprot_accession": pl.String,
            "function_friendly": pl.String,
            "tagline": pl.String,
            "model_id": pl.String,
            "generated_at": pl.Datetime(time_unit="us"),
        }
    ),
    "llm/v2026_12/protein_rewrites.parquet",
)

write(
    pl.DataFrame(
        schema={
            "uniprot_accession": pl.String,
            "gene_symbol": pl.String,
            "length_bucket": pl.String,
            "has_source_text": pl.Boolean,
            "null_parity_ok": pl.Boolean,
            "tagline_word_count": pl.Int32,
            "tagline_length_ok": pl.Boolean,
            "no_em_dash_ok": pl.Boolean,
            "no_tag_leak_ok": pl.Boolean,
            "deterministic_pass": pl.Boolean,
            "is_faithful": pl.Boolean,
            "is_accessible": pl.Boolean,
            "unsupported_claims_json": pl.String,
            "rationale": pl.String,
            "eval_model_id": pl.String,
            "evaluated_at": pl.Datetime(time_unit="us"),
        }
    ),
    "llm/v2026_12/llm_rewrite_eval.parquet",
)

# --- ML outputs ---
write(
    pl.DataFrame(
        schema={
            "uniprot_accession": pl.String,
            "umap_x": pl.Float32,
            "umap_y": pl.Float32,
            "was_truncated": pl.Boolean,
        }
    ),
    "ml/fact_embedding.parquet",
)

write(
    pl.DataFrame(
        schema={
            "uniprot_accession": pl.String,
            "neighbor_accession": pl.String,
            "similarity": pl.Float32,
            "rank": pl.Int32,
        }
    ),
    "ml/fact_protein_neighbor.parquet",
)

write(
    pl.DataFrame(
        schema={
            "uniprot_accession": pl.String,
            "protein_pos": pl.Int32,
            "ref_aa": pl.String,
            "alt_aa": pl.String,
            "esm2_llr": pl.Float32,
            "log_p_ref": pl.Float32,
            "log_p_alt": pl.Float32,
            "was_windowed": pl.Boolean,
            "model_version": pl.String,
            "computed_at": pl.Datetime(time_unit="us"),
        }
    ),
    "ml/fact_variant_esm2_score.parquet",
)
