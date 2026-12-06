"""Page 2: Proteome Atlas (20,431-protein ESM-2 UMAP explorer).

Placeholder shell wired for Checkpoint 1 navigation; full UMAP and lasso
fold-enrichment profiler will be implemented in Checkpoint 2.
"""

from apps.ui.components import primitives


def render() -> None:
    """Render the Proteome Atlas page shell."""
    primitives.page_header(
        "Proteome Atlas",
        "Human Proteome Map (20,431 Proteins)",
        (
            "ESM-2 sequence-embedding landscape with dynamic tractability, "
            "constraint, and pathway overlays."
        ),
    )
    primitives.empty_state(
        "Checkpoint 2 in progress",
        (
            "The interactive 20,431-protein WebGL UMAP and fold-enrichment cluster "
            "profiler will be built in the next checkpoint."
        ),
    )
