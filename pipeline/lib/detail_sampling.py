"""Local Close-Up Pixel Budget & Direct Single-Pass High-Res Assembly (`pipeline-v1.5`).

Inspired by Live2D-AutoRig's `rig_lab/sampling.py` (MIT) and tailored directly to our
`plan-layers` `requests.json` workflow:

Why this exists:
  In a full-body or knee-length portrait, eyes, bangs, and collars occupy only a tiny fraction
  of the canvas. When you paint or generate those parts as high-resolution local close-ups,
  shrinking them down to a 2K intermediate canvas and later upscaling destroys fine eyelashes
  and iris gradients.

What this module does:
  1. Computes per-layer (and optional per-feature) effective pixel sampling margins across
     multiple target delivery canvases (e.g. 2K / 3K / 4K / 8K long-edge).
  2. Flags every part with `margin < 1.0` (`needs_enlargement`) so you know exactly which
     regions benefit from tighter local close-up painting.
  3. With `emit_tiles=True`, strips transparent crop padding in exact fractional coordinates
     and resamples ONCE directly from the raw close-up PNG to the target canvas rectangle
     (using Pillow `resize(..., box=...)`), writing ready-to-pack tiles + `tile_coords.json`.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PIL import Image

from lib.config import write_json


def scaled_canvas_size(src_w: int, src_h: int, long_edge: int) -> tuple[int, int]:
    scale = long_edge / float(max(src_w, src_h))
    return max(1, int(round(src_w * scale))), max(1, int(round(src_h * scale)))


def map_rect(rect: list[int], src_w: int, src_h: int, dst_w: int, dst_h: int) -> list[int]:
    """Map [x0, y0, x1, y1] from source canvas to target canvas with shared boundary rounding."""
    sx = dst_w / float(src_w)
    sy = dst_h / float(src_h)
    x0 = int(round(rect[0] * sx))
    y0 = int(round(rect[1] * sy))
    x1 = max(x0 + 1, int(round(rect[2] * sx)))
    y1 = max(y0 + 1, int(round(rect[3] * sy)))
    return [x0, y0, min(dst_w, x1), min(dst_h, y1)]


def compute_detail_budget(
    source_size: tuple[int, int],
    jobs: list[dict[str, Any]],
    parts_dir: Path | None = None,
    long_edges: list[int] | None = None,
    features: dict[str, dict[str, dict[str, Any]]] | None = None,
    emit_tiles_edge: int | None = None,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    """Evaluate effective pixel sampling margins across target canvases and optionally export direct tiles."""
    src_w, src_h = int(source_size[0]), int(source_size[1])
    edges = sorted({int(e) for e in (long_edges or [max(src_w, src_h), 4096, 8192])})
    if emit_tiles_edge is not None and emit_tiles_edge not in edges:
        edges.append(int(emit_tiles_edge))
        edges.sort()

    targets = {edge: list(scaled_canvas_size(src_w, src_h, edge)) for edge in edges}
    feat_map = features or {}

    layers_report: dict[str, Any] = {}
    enlarge_by_edge: dict[str, list[str]] = {str(e): [] for e in edges}
    tiles_manifest: list[dict[str, Any]] = []

    tiles_dir: Path | None = None
    if emit_tiles_edge is not None and out_dir is not None:
        tiles_dir = out_dir / f"tiles_{emit_tiles_edge}"
        tiles_dir.mkdir(parents=True, exist_ok=True)

    for job in jobs:
        name = job["name"]
        x0, y0, x1, y1 = [int(v) for v in job["rect"]]
        dx, dy = [int(v) for v in job["offset"]]
        cw, ch = [int(v) for v in job["size"]]
        rw, rh = max(1, x1 - x0), max(1, y1 - y0)

        raw_path = (parts_dir / job["output"]) if parts_dir is not None else None
        has_file = bool(raw_path and raw_path.is_file())
        if has_file:
            with Image.open(raw_path) as im:
                raw_w, raw_h = im.size
        else:
            raw_w, raw_h = cw, ch

        # Fractional active crop box inside raw returned PNG (strips transparent padding without rounding drift)
        fx0 = raw_w * (dx / float(cw))
        fy0 = raw_h * (dy / float(ch))
        fx1 = raw_w * ((dx + rw) / float(cw))
        fy1 = raw_h * ((dy + rh) / float(ch))
        eff_w = max(1.0, fx1 - fx0)
        eff_h = max(1.0, fy1 - fy0)

        per_edge: dict[str, Any] = {}
        for edge in edges:
            dw, dh = targets[edge]
            t_rect = map_rect([x0, y0, x1, y1], src_w, src_h, dw, dh)
            tw, th = max(1, t_rect[2] - t_rect[0]), max(1, t_rect[3] - t_rect[1])
            margin = min(eff_w / float(tw), eff_h / float(th))
            needs_up = margin < 1.0
            if needs_up:
                enlarge_by_edge[str(edge)].append(name)
            per_edge[str(edge)] = {
                "target_rect": t_rect,
                "target_size": [tw, th],
                "sampling_margin": round(margin, 3),
                "needs_enlargement": needs_up,
            }

        # Optional fine sub-feature pixel budget (e.g. eye highlight, eyelash stroke)
        feat_report: dict[str, Any] = {}
        for fname, fspec in feat_map.get(name, {}).items():
            f_src = fspec.get("source")
            f_raw = fspec.get("raw")
            if not f_src or len(f_src) != 2:
                continue
            f_edges: dict[str, Any] = {}
            for edge in edges:
                dw, dh = targets[edge]
                scale = dw / float(src_w)
                ftw = max(1.0, float(f_src[0]) * scale)
                fth = max(1.0, float(f_src[1]) * scale)
                if f_raw and len(f_raw) == 2:
                    fm = min(float(f_raw[0]) / ftw, float(f_raw[1]) / fth)
                    f_edges[str(edge)] = {"target_size": [round(ftw, 1), round(fth, 1)], "sampling_margin": round(fm, 3), "needs_enlargement": fm < 1.0}
                else:
                    f_edges[str(edge)] = {"target_size": [round(ftw, 1), round(fth, 1)], "sampling_margin": None, "needs_enlargement": None}
            feat_report[fname] = f_edges

        layers_report[name] = {
            "source_rect": [x0, y0, x1, y1],
            "raw_file": str(raw_path) if has_file else None,
            "raw_size": [raw_w, raw_h],
            "effective_pixels": [round(eff_w, 1), round(eff_h, 1)],
            "edges": per_edge,
            "features": feat_report,
        }

        # Direct single-pass high-res tile export (zero intermediate downscale!)
        if tiles_dir is not None and has_file and raw_path is not None:
            e_info = per_edge[str(emit_tiles_edge)]
            tx0, ty0, tx1, ty1 = e_info["target_rect"]
            tw, th = e_info["target_size"]
            with Image.open(raw_path) as im:
                rgba = im.convert("RGBA")
                # Resample ONCE directly from exact unpadded fractional region to target size
                direct = rgba.resize((tw, th), Image.Resampling.LANCZOS, box=(fx0, fy0, fx1, fy1))
            bbox = direct.getchannel("A").point(lambda a: 255 if a > 7 else 0).getbbox()
            if not bbox:
                raise ValueError(f"empty tile for {name} after stripping padding")
            trimmed = direct.crop(bbox)
            tile_name = f"{name}.png"
            trimmed.save(tiles_dir / tile_name)
            tiles_manifest.append({
                "name": name,
                "path": tile_name,
                "left": tx0 + bbox[0],
                "top": ty0 + bbox[1],
                "w": trimmed.width,
                "h": trimmed.height,
                "draw_order": int(job.get("draw_order", 100)),
                "sampling_margin": e_info["sampling_margin"],
            })

    report: dict[str, Any] = {
        "source_size": [src_w, src_h],
        "target_canvases": {str(k): v for k, v in targets.items()},
        "needs_enlargement": enlarge_by_edge,
        "layers": layers_report,
    }
    if tiles_dir is not None:
        report["direct_tiles"] = {
            "long_edge": emit_tiles_edge,
            "canvas_size": targets[int(emit_tiles_edge)],
            "tiles_dir": str(tiles_dir),
            "count": len(tiles_manifest),
            "tiles": tiles_manifest,
        }
        write_json(tiles_dir / "tile_coords.json", {
            "canvas": {"width": targets[int(emit_tiles_edge)][0], "height": targets[int(emit_tiles_edge)][1]},
            "psd_layers": tiles_manifest,
        })

    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        write_json(out_dir / "detail_budget.json", report)
    return report
