"""Client-side 3D AlphaFold DB structure viewer using 3Dmol.js (0 MB R2 storage).

Fetches the AlphaFold monomer mmCIF directly in the browser from
``https://alphafold.ebi.ac.uk/files/AF-{accession}-F1-model_v4.cif``.
Colors either by AlphaFold standard 4-band pLDDT confidence (``theme.PLDDT_BANDS``)
or by ClinVar missense hotspots (Pathogenic crimson vs. Benign blue).
Strictly scoped to Page 3 Tab 1 (Structure and Variants).
"""

import html
import json
from collections.abc import Sequence
from typing import Literal

import streamlit.components.v1 as components

from apps.ui import theme

ColorMode = Literal["plddt", "clinvar"]


def alphafold_api_url(accession: str) -> str:
    """Return the AlphaFold DB prediction metadata API URL for a UniProt accession."""
    safe_acc = "".join(ch for ch in accession.strip().upper() if ch.isalnum() or ch in {"_", "-"})
    return f"https://alphafold.ebi.ac.uk/api/prediction/{safe_acc}"


def alphafold_cif_url(accession: str) -> str:
    """Return the fallback AlphaFold DB mmCIF URL for a UniProt accession."""
    safe_acc = "".join(ch for ch in accession.strip().upper() if ch.isalnum() or ch in {"_", "-"})
    return f"https://alphafold.ebi.ac.uk/files/AF-{safe_acc}-F1-model_v4.cif"


def build_structure_viewer_html(
    accession: str,
    *,
    color_mode: ColorMode = "plddt",
    pathogenic_positions: Sequence[int] = (),
    benign_positions: Sequence[int] = (),
    height: int = 430,
) -> str:
    """Generate self-contained HTML embedding a 3Dmol.js AlphaFold canvas."""
    api_url = alphafold_api_url(accession)
    cif_url = alphafold_cif_url(accession)
    safe_acc = html.escape(accession.strip().upper())
    path_json = json.dumps(sorted({int(p) for p in pathogenic_positions if int(p) > 0}))
    ben_json = json.dumps(sorted({int(p) for p in benign_positions if int(p) > 0}))

    c_vhigh = theme.SEMANTIC.plddt_very_high
    c_conf = theme.SEMANTIC.plddt_confident
    c_low = theme.SEMANTIC.plddt_low
    c_vlow = theme.SEMANTIC.plddt_very_low
    c_path = theme.SEMANTIC.clinvar_pathogenic
    c_ben = theme.CLINVAR_BENIGN_COLOR
    c_bg = theme.CHROME.surface_bg
    c_ink = theme.CHROME.ink_primary
    c_muted = theme.CHROME.ink_muted
    c_border = theme.CHROME.border_subtle
    c_backbone = theme.SEMANTIC.null_gray

    # 1. Resolve latest cifUrl via AlphaFold API with fallback to static model_v4.cif.
    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<script src="https://3Dmol.org/build/3Dmol-min.js"></script>
<style>
  html, body {{ margin: 0; padding: 0; background: {c_bg};
               font-family: {theme.TYPOGRAPHY.sans_stack}; }}
  #wrap {{ position: relative; width: 100%; height: {height}px;
          border-radius: {theme.RADII.tile_px}px; overflow: hidden;
          background: {c_bg}; border: 1px solid {c_border}; }}
  #viewer {{ width: 100%; height: 100%; position: relative; }}
  #status {{ position: absolute; inset: 0; display: flex; flex-direction: column;
            align-items: center; justify-content: center; text-align: center; padding: 24px;
            color: {c_muted}; font-size: 13px; background: {c_bg}; z-index: 5; }}
  #status strong {{ color: {c_ink}; font-size: 14px; margin-bottom: 6px; }}
</style>
</head>
<body>
<div id="wrap">
  <div id="status">
    <strong>Loading AlphaFold DB model ({safe_acc})</strong>
    <span>Fetching mmCIF client-side from alphafold.ebi.ac.uk...</span>
  </div>
  <div id="viewer"></div>
</div>
<script>
(function() {{
  const apiUrl = {json.dumps(api_url)};
  const fallbackCifUrl = {json.dumps(cif_url)};
  const colorMode = {json.dumps(color_mode)};
  const pathResi = {path_json};
  const benResi = {ben_json};
  const statusEl = document.getElementById("status");
  const viewerEl = document.getElementById("viewer");

  if (typeof $3Dmol === "undefined") {{
    statusEl.innerHTML =
      "<strong>3D viewer script unavailable</strong>" +
      "<span>3Dmol.js could not load from CDN. Check network access.</span>";
    return;
  }}

  async function resolveCifText() {{
    try {{
      const metaResp = await fetch(apiUrl);
      if (metaResp.ok) {{
        const entries = await metaResp.json();
        if (Array.isArray(entries) && entries.length > 0 && entries[0].cifUrl) {{
          const cifResp = await fetch(entries[0].cifUrl);
          if (cifResp.ok) return await cifResp.text();
        }}
      }}
    }} catch (_) {{}}
    const fallbackResp = await fetch(fallbackCifUrl);
    if (!fallbackResp.ok) throw new Error("HTTP " + fallbackResp.status);
    return await fallbackResp.text();
  }}

  resolveCifText()
    .then(function(cifText) {{
      statusEl.style.display = "none";
      const viewer = $3Dmol.createViewer(viewerEl, {{ backgroundColor: {json.dumps(c_bg)} }});
      viewer.addModel(cifText, "cif");
      if (colorMode === "clinvar") {{
        const bbStyle = {{ cartoon: {{ color: {json.dumps(c_backbone)}, opacity: 0.92 }} }};
        viewer.setStyle({{}}, bbStyle);
        if (benResi.length > 0) {{
          const benStyle = {{ sphere: {{ color: {json.dumps(c_ben)}, scale: 0.55 }} }};
          viewer.addStyle({{ resi: benResi }}, benStyle);
        }}
        if (pathResi.length > 0) {{
          const pathStyle = {{ sphere: {{ color: {json.dumps(c_path)}, scale: 0.65 }} }};
          viewer.addStyle({{ resi: pathResi }}, pathStyle);
        }}
      }} else {{
        viewer.setStyle({{}}, {{
          cartoon: {{
            colorfunc: function(atom) {{
              const b = atom.b || 0;
              if (b >= 90) return {json.dumps(c_vhigh)};
              if (b >= 70) return {json.dumps(c_conf)};
              if (b >= 50) return {json.dumps(c_low)};
              return {json.dumps(c_vlow)};
            }}
          }}
        }});
      }}
      viewer.zoomTo();
      viewer.render();
    }})
    .catch(function() {{
      statusEl.innerHTML =
        "<strong>No single-fragment AlphaFold monomer available for {safe_acc}</strong>" +
        "<span>Proteins >2,700 aa or non-canonical isoforms are excluded in AlphaFold DB.</span>";
    }});
}})();
</script>
</body>
</html>"""


def render_structure_viewer(
    accession: str,
    *,
    color_mode: ColorMode = "plddt",
    pathogenic_positions: Sequence[int] = (),
    benign_positions: Sequence[int] = (),
    height: int = 430,
) -> None:
    """Mount the interactive 3D AlphaFold viewer inside Streamlit."""
    markup = build_structure_viewer_html(
        accession,
        color_mode=color_mode,
        pathogenic_positions=pathogenic_positions,
        benign_positions=benign_positions,
        height=height,
    )
    components.html(markup, height=height + 6, scrolling=False)
