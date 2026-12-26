"""Stage 1.5: Visual Fidelity Layer Alignment & Source RGB Restoration (`fit-layers`).

Runs non-destructive front-to-back integer alignment and 3x3 interior RGB color restoration
against `master_front.png`, writing fitted PNGs into `output_dir/layer_fit/fitted_parts/`
alongside before/after 5x difference heatmaps (`diff_5x_before.jpg`, `diff_5x_after.jpg`).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from lib.layer_fit import fit_configured_layers


def run(cfg: dict[str, Any], out_dir: Path | None = None) -> dict[str, Any]:
    _, summary = fit_configured_layers(cfg, out_dir=out_dir, save_fitted_pngs=True)
    b = summary["before"]
    a = summary["after"]
    print(
        f"FIT_LAYERS DONE: restored={summary['total_restored_pixels']:,} px, "
        f"aligned={len(summary['aligned_layers'])} layers",
        flush=True,
    )
    print(
        f"  MAE global: {b['global_mae']:.3f} -> {a['global_mae']:.3f} | "
        f"fg: {b['fg_mae']:.3f} -> {a['fg_mae']:.3f} | "
        f"head: {b['head_mae']:.3f} -> {a['head_mae']:.3f} | "
        f"fg<=10: {b['fg_pct_le10']:.1f}% -> {a['fg_pct_le10']:.1f}%",
        flush=True,
    )
    top3 = a.get("visible_regions", [])[:5]
    if top3:
        print(
            "  Top visible MAE regions (after): "
            + ", ".join(f"{r['name']}({r['mae']:.2f})" for r in top3),
            flush=True,
        )
    return summary
