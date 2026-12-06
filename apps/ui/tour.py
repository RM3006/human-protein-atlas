"""Guided 90-second tour content across the four Protein Atlas v2 workbench pages.

Every stop links directly to a workbench destination page and anchor protein
accession so visitors experience the complete discovery-to-validation workflow.
"""

from dataclasses import dataclass
from typing import Literal

PageKey = Literal["discover", "atlas", "target", "ai_lab"]


@dataclass(frozen=True)
class TourStep:
    """Single narrated stop in the 90-second Guided Tour."""

    page_key: PageKey
    page_label: str
    accession: str
    title: str
    narration: str


TOUR_STEPS: tuple[TourStep, ...] = (
    TourStep(
        page_key="discover",
        page_label="Target Discovery",
        accession="P00533",
        title="Start from a disease, not a single protein",
        narration=(
            "Target Discovery ranks all ~20,429 human proteins linked to a disease using "
            "human genetics, gnomAD tolerance (LOEUF), organ specificity (HPA Tau), and "
            "Open Targets tractability. Use the Opportunity Landscape to spot untapped "
            "candidates in the top-right quadrant and compare any two proteins side by side."
        ),
    ),
    TourStep(
        page_key="atlas",
        page_label="Proteome Atlas",
        accession="P00533",
        title="Explore all 20,429 human proteins in ESM-2 space",
        narration=(
            "Every dot is a human protein positioned by amino-acid sequence similarity. "
            "Switch overlays between drug readiness, clinical phase, organ focus, or "
            "top-level Reactome pathways, and drag a lasso or box to profile biological "
            "fold enrichment against the full human proteome background."
        ),
    ),
    TourStep(
        page_key="target",
        page_label="Target Deep-Dive",
        accession="P00533",
        title="Inspect EGFR in 3D structure and multi-omics depth",
        narration=(
            "Target Deep-Dive isolates four evidence views: 3D AlphaFold pLDDT and ClinVar "
            "missense hotspots (Tab 1), separated 8-channel Open Targets disease evidence "
            "(Tab 2), faceted ChEMBL pharmacology and safety alerts (Tab 3), and HPA bulk "
            "mRNA plus STRING physical interactions (Tab 4)."
        ),
    ),
    TourStep(
        page_key="target",
        page_label="Target Deep-Dive",
        accession="P14416",
        title="Uncapped pharmacology and clinical safety on DRD2",
        narration=(
            "Unlike v1 capped counts, every KPI reflects true uncapped clinical drug, "
            "disease, and interaction counts. Open Tab 3 (Pharmacology & Safety) to inspect "
            "DRD2's potency vs. off-target selectivity across ChEMBL assays, withdrawn drug "
            "flags, and Open Targets safety liabilities."
        ),
    ),
    TourStep(
        page_key="ai_lab",
        page_label="AI Lab and Releases",
        accession="P04637",
        title="Audit the AI models and track release history",
        narration=(
            "AI Lab surfaces whitened ESM-2 druggability transfer hypotheses (>= 0.70 "
            "calibrated cosine), our zero-shot ClinVar ROC/PR benchmark across 28,000 "
            "2+ star variants, epoch-safe Open Targets multi-release shifts, and real "
            "failure cases from our 93% LLM faithfulness audit."
        ),
    ),
)


def progress_label(step_index: int) -> str:
    """Return human-readable progress counter such as 'Step 1 of 5'."""
    return f"Step {step_index + 1} of {len(TOUR_STEPS)}"


def is_first_step(step_index: int) -> bool:
    """Return True when on the opening step."""
    return step_index <= 0


def is_last_step(step_index: int) -> bool:
    """Return True when on the final step."""
    return step_index >= len(TOUR_STEPS) - 1
