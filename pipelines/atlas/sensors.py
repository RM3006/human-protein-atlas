"""Dagster sensor checking upstream UniProt and Open Targets releases."""

import json
import re
from typing import Any

import httpx
from dagster import (
    AssetKey,
    DefaultSensorStatus,
    RunRequest,
    SensorEvaluationContext,
    SkipReason,
    sensor,  # pyright: ignore[reportUnknownVariableType]
)

from atlas.assets.ingest.opentargets import OT_VERSION

UNIPROT_HEAD_URL = (
    "https://rest.uniprot.org/uniprotkb/search?query=reviewed:true+AND+organism_id:9606&size=1"
)
OT_ROOT_URL = "https://ftp.ebi.ac.uk/pub/databases/opentargets/platform/"
_OT_RELEASE_RE = re.compile(r'href="(\d{2}\.\d{2})/"')


def parse_latest_ot_release(html: str) -> str | None:
    """Return the newest YY.MM Open Targets release tag from FTP directory HTML."""
    matches = _OT_RELEASE_RE.findall(html)
    if not matches:
        return None
    return max(matches, key=lambda v: tuple(int(p) for p in v.split(".")))


def detect_upstream_releases(client: httpx.Client) -> dict[str, str | None]:
    """Query UniProt headers and Open Targets FTP index for active release tags."""
    # 1. Read UniProt's x-uniprot-release header with a single-record query.
    up_resp = client.get(UNIPROT_HEAD_URL, timeout=30.0)
    up_resp.raise_for_status()
    uniprot_release = up_resp.headers.get("x-uniprot-release")

    # 2. Parse the newest YY.MM directory from Open Targets EBI FTP.
    ot_resp = client.get(OT_ROOT_URL, follow_redirects=True, timeout=30.0)
    ot_resp.raise_for_status()
    ot_release = parse_latest_ot_release(ot_resp.text)

    return {"uniprot": uniprot_release, "opentargets": ot_release}


@sensor(
    asset_selection=[
        AssetKey("uniprot_human_reviewed_raw"),
        AssetKey("ot_targets_raw"),
        AssetKey("ot_diseases_raw"),
        AssetKey("ot_associations_raw"),
        AssetKey("ot_drugs_raw"),
        AssetKey("ot_drug_molecules_raw"),
    ],
    minimum_interval_seconds=24 * 60 * 60,
    default_status=DefaultSensorStatus.STOPPED,
)
def upstream_release_sensor(context: SensorEvaluationContext) -> Any:
    """Trigger Bronze ingest when UniProt or Open Targets publishes a new release."""
    with httpx.Client() as client:
        current = detect_upstream_releases(client)

    previous: dict[str, str | None] = (
        json.loads(context.cursor)
        if context.cursor
        else {"uniprot": None, "opentargets": OT_VERSION}
    )

    # 1. Trigger a run only when a new release tag differs from the recorded cursor.
    changed_sources = [
        src
        for src, release in current.items()
        if release is not None and release != previous.get(src)
    ]
    if not changed_sources:
        return SkipReason(
            f"No new upstream release (uniprot={current['uniprot']}, "
            f"opentargets={current['opentargets']})."
        )

    context.update_cursor(json.dumps(current))
    return RunRequest(
        run_key=f"{current['uniprot']}__{current['opentargets']}",
        tags={"changed_sources": ",".join(changed_sources)},
    )
