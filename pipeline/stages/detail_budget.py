"""Stage 1.2: Local Close-Up Pixel Budget & Direct High-Res Tile Export (`detail-budget`).

Evaluates effective sampling margins for planned close-up parts across 2K/3K/4K/8K target
canvases and optionally resamples raw close-up returns ONCE directly onto the target canvas
(`--tiles --long-edge 4096|8192`) without shrinking through a low-res intermediate canvas.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from lib.detail_sampling import compute_detail_budget


def run(
    cfg: dict[str, Any],
    plan_dir: Path | None = None,
    long_edges: list[int] | None = None,
    emit_tiles_edge: int | None = None,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    out_root = Path(cfg["paths"]["output_dir"])
    pdir = plan_dir or (out_root / "plan")
    req_path = pdir / "requests.json"
    src_path = pdir / "source.json"
    if not req_path.is_file():
        raise FileNotFoundError(f"requests.json missing in {pdir} (run `plan-layers --plan <plan.json>` first)")

    jobs = json.loads(req_path.read_text(encoding="utf-8-sig"))
    if src_path.is_file():
        src_size = tuple(json.loads(src_path.read_text(encoding="utf-8-sig"))["size"])
    else:
        c = cfg.get("canvas", {"width": 1728, "height": 3072})
        src_size = (int(c["width"]), int(c["height"]))

    parts_dir = pdir / "parts"
    target_out = out_dir or (out_root / "detail_budget")
    features = cfg.get("detail_features", {})

    report = compute_detail_budget(
        source_size=src_size,
        jobs=jobs,
        parts_dir=parts_dir if parts_dir.is_dir() else None,
        long_edges=long_edges,
        features=features,
        emit_tiles_edge=emit_tiles_edge,
        out_dir=target_out,
    )

    print(f"DETAIL_BUDGET DONE: {len(jobs)} layers -> {target_out / 'detail_budget.json'}", flush=True)
    for edge, csize in report["target_canvases"].items():
        short_list = report["needs_enlargement"].get(edge, [])
        print(
            f"  Long-edge {edge} ({csize[0]}x{csize[1]}): "
            f"{len(jobs) - len(short_list)}/{len(jobs)} sufficient, "
            f"{len(short_list)} need enlargement"
            + (f" [{', '.join(short_list[:5])}]" if short_list else ""),
            flush=True,
        )
    if "direct_tiles" in report:
        dt = report["direct_tiles"]
        print(f"  DIRECT_TILES: exported {dt['count']} tiles @ {dt['canvas_size']} -> {dt['tiles_dir']}", flush=True)
    return report
