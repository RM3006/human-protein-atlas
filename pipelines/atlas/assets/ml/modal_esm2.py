"""Modal App: ESM-2 t33_650M batch inference and masked-marginal scoring on A10G GPU.

Provides two entry-points:
1. ``embed_batch``: mean-pooled 1280-dim embeddings for protein sequences.
2. ``score_variants_batch``: zero-shot masked-marginal log-likelihood ratios
   (LLR = log P(alt) - log P(wt)) for missense variants using a centered
   1022-residue sequence window on long proteins.

Both ``EsmModel`` and ``EsmForMaskedLM`` weights are baked into the Modal image at
build time to avoid cold-start downloads.
"""

from __future__ import annotations

from typing import Any

import modal

ESM_MODEL = "facebook/esm2_t33_650M_UR50D"
# 1. ESM-2 context window is 1024 tokens; <cls> and <eos> consume 2 slots.
MAX_SEQ_LEN = 1022


def _download_model() -> None:
    from transformers import (  # type: ignore[import-untyped]
        EsmForMaskedLM,
        EsmModel,
        EsmTokenizer,
    )

    EsmTokenizer.from_pretrained(ESM_MODEL)
    EsmModel.from_pretrained(ESM_MODEL)
    EsmForMaskedLM.from_pretrained(ESM_MODEL)


image = (
    modal.Image.debian_slim(python_version="3.11")
    .pip_install("torch>=2.4", "transformers>=4.40", "numpy>=1.26")
    .run_function(_download_model)
)

app = modal.App("atlas-esm2", image=image)


def truncate_sequence(seq: str, max_len: int = MAX_SEQ_LEN) -> tuple[str, bool]:
    """Clip seq to max_len residues; second element flags whether clipping occurred."""
    if len(seq) > max_len:
        return seq[:max_len], True
    return seq, False


def extract_centered_window(
    seq: str,
    pos_1based: int,
    max_len: int = MAX_SEQ_LEN,
) -> tuple[str, int, bool]:
    """Extract a sequence window of at most ``max_len`` centered on ``pos_1based``.

    Returns ``(window_seq, local_pos_1based, was_windowed)``.
    """
    seq_len = len(seq)
    if pos_1based < 1 or pos_1based > seq_len:
        raise ValueError(f"pos_1based={pos_1based} out of bounds for sequence length {seq_len}")
    if seq_len <= max_len:
        return seq, pos_1based, False

    half = max_len // 2
    start = max(0, pos_1based - 1 - half)
    end = start + max_len
    if end > seq_len:
        end = seq_len
        start = max(0, end - max_len)
    window = seq[start:end]
    local_pos = pos_1based - start
    return window, local_pos, True


@app.function(  # pyright: ignore[reportUnknownMemberType]
    gpu="A10G",
    timeout=3600,
    max_containers=5,
)
def embed_batch(sequences: list[str]) -> list[tuple[list[float], bool]]:
    """Mean-pool ESM-2 last hidden state for a batch of amino-acid sequences.

    Produces: one (1280-dim embedding, was_truncated) tuple per input sequence.
    Depends on: ESM-2 t33_650M baked into the Modal image.
    All computation runs in fp16 to fit batches of 256 on a single A10G (24 GB).
    """
    import torch  # type: ignore[import-untyped]
    from transformers import EsmModel, EsmTokenizer  # type: ignore[import-untyped]

    tokenizer = EsmTokenizer.from_pretrained(ESM_MODEL)
    model = EsmModel.from_pretrained(ESM_MODEL, torch_dtype=torch.float16)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = model.to(device)
    model.eval()

    clipped_seqs, flags = zip(*(truncate_sequence(s) for s in sequences), strict=True)

    inputs = tokenizer(
        list(clipped_seqs),
        return_tensors="pt",
        padding=True,
        truncation=False,  # already truncated above; avoids silent double-truncation
        max_length=MAX_SEQ_LEN + 2,
    )
    inputs = {k: v.to(device) for k, v in inputs.items()}

    with torch.no_grad():
        outputs = model(**inputs)

    # 1. Mean-pool over all non-padding tokens (includes <cls> and <eos>).
    hidden: torch.Tensor = outputs.last_hidden_state  # (B, L, 1280) fp16
    mask: torch.Tensor = inputs["attention_mask"].unsqueeze(-1).float()  # (B, L, 1)
    summed = (hidden.float() * mask).sum(dim=1)  # (B, 1280)
    counts = mask.sum(dim=1).clamp(min=1.0)  # (B, 1)
    embeddings = (summed / counts).cpu().numpy()  # (B, 1280) float32

    return [
        (row.tolist(), bool(was_truncated))
        for row, was_truncated in zip(embeddings, flags, strict=True)
    ]


@app.function(  # pyright: ignore[reportUnknownMemberType]
    gpu="A10G",
    timeout=3600,
    max_containers=5,
)
def score_variants_batch(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compute zero-shot ESM-2 masked-marginal log-likelihood ratios for variants.

    Each input dict requires ``uniprot_accession``, ``sequence``, ``protein_pos``,
    ``ref_aa``, and ``alt_aa``. Deduplicates identical ``(window_seq, local_pos)``
    sites within the batch so multi-allelic positions share a single forward pass.
    """
    import torch  # type: ignore[import-untyped]
    import torch.nn.functional as f  # type: ignore[import-untyped]
    from transformers import EsmForMaskedLM, EsmTokenizer  # type: ignore[import-untyped]

    if not items:
        return []

    tokenizer = EsmTokenizer.from_pretrained(ESM_MODEL)
    model = EsmForMaskedLM.from_pretrained(ESM_MODEL, torch_dtype=torch.float16)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = model.to(device)
    model.eval()
    mask_token_id: int = int(tokenizer.mask_token_id)

    # 1. Extract variant-centered windows and deduplicate unique masked sequence sites.
    site_to_logprobs: dict[tuple[str, int], Any] = {}
    resolved: list[tuple[dict[str, Any], str, int, bool]] = []
    for item in items:
        window_seq, local_pos, was_windowed = extract_centered_window(
            str(item["sequence"]),
            int(item["protein_pos"]),
        )
        resolved.append((item, window_seq, local_pos, was_windowed))
        site_key = (window_seq, local_pos)
        if site_key not in site_to_logprobs:
            site_to_logprobs[site_key] = None

    unique_sites = list(site_to_logprobs.keys())
    mini_batch_size = 16

    # 2. Run masked forward passes over unique (window_seq, local_pos) pairs.
    for start_idx in range(0, len(unique_sites), mini_batch_size):
        batch_sites = unique_sites[start_idx : start_idx + mini_batch_size]
        seqs = [s[0] for s in batch_sites]
        encoded = tokenizer(
            seqs,
            return_tensors="pt",
            padding=True,
            truncation=False,
            max_length=MAX_SEQ_LEN + 2,
        )
        input_ids: torch.Tensor = encoded["input_ids"].clone()
        for row_idx, (_, local_pos) in enumerate(batch_sites):
            # Token index 0 is <cls>, so 1-based residue pos maps directly to local_pos.
            input_ids[row_idx, local_pos] = mask_token_id

        inputs = {
            "input_ids": input_ids.to(device),
            "attention_mask": encoded["attention_mask"].to(device),
        }
        with torch.no_grad():
            logits = model(**inputs).logits  # (B, L, V) fp16

        for row_idx, site_key in enumerate(batch_sites):
            _, local_pos = site_key
            site_logits = logits[row_idx, local_pos, :].float()
            site_to_logprobs[site_key] = f.log_softmax(site_logits, dim=-1).cpu()

    # 3. Evaluate masked-marginal LLR = log P(alt) - log P(ref) for each variant.
    results: list[dict[str, Any]] = []
    for item, window_seq, local_pos, was_windowed in resolved:
        log_probs = site_to_logprobs[(window_seq, local_pos)]
        ref_aa = str(item["ref_aa"])
        alt_aa = str(item["alt_aa"])
        ref_id = int(tokenizer.convert_tokens_to_ids(ref_aa))
        alt_id = int(tokenizer.convert_tokens_to_ids(alt_aa))
        log_p_ref = float(log_probs[ref_id].item())
        log_p_alt = float(log_probs[alt_id].item())
        results.append(
            {
                "uniprot_accession": str(item["uniprot_accession"]),
                "protein_pos": int(item["protein_pos"]),
                "ref_aa": ref_aa,
                "alt_aa": alt_aa,
                "esm2_llr": log_p_alt - log_p_ref,
                "log_p_ref": log_p_ref,
                "log_p_alt": log_p_alt,
                "was_windowed": was_windowed,
            }
        )
    return results
