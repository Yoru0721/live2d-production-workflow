"""Stage 1.5 / 2 Visual Fidelity Engine (`pipeline-v1.5`): Layer Alignment & Source Color Restoration.

Inspired by Live2D-AutoRig's `layer_fit.py` (MIT) and extended for our 2K RGBA Live2D pipeline:
- Processes visible layers strictly FRONT-TO-BACK against `master_front.png` so foreground art
  protects occluded underpaint beneath it (never erases painted continuations behind hair/collars).
- `align`: searches bounded integer translations (2..8 px) over high-opacity visible pixels.
- `restore`: restores exact source RGB from `master_front.png` strictly on 3x3 interior opaque
  unobstructed pixels within `max_delta` (default 24), preserving edge AA and alpha verbatim.
- Alternate/toggle/shadow layers automatically default to `keep`.
- Produces a 5x amplified rest-composite difference heatmap and per-layer visible MAE ranking.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from lib.config import resolve_path, write_json, WORKSPACE_ROOT

FIT_MODES = ("keep", "align", "restore", "align_restore")

# Layers that should default to `keep` (alternate poses, toggles, deterministic overlays)
DEFAULT_KEEP_EXACT = {
    "cheek_blush",
    "hair_shadow_face",
    "hair_crown_back",
    "eye_L_closed",
    "eye_R_closed",
    "mouth_cavity",
    "mouth_tongue",
    "mouth_teeth",
    "mouth_lip_open",
    "mouth_pout",
}


def _erode3x3(mask: np.ndarray) -> np.ndarray:
    """Pure-NumPy 3x3 binary erosion with zero-padded border (no OpenCV dependency)."""
    h, w = mask.shape
    if h < 3 or w < 3:
        return np.zeros((h, w), dtype=bool)
    out = np.zeros((h, w), dtype=bool)
    out[1:-1, 1:-1] = (
        mask[:-2, :-2] & mask[:-2, 1:-1] & mask[:-2, 2:]
        & mask[1:-1, :-2] & mask[1:-1, 1:-1] & mask[1:-1, 2:]
        & mask[2:, :-2] & mask[2:, 1:-1] & mask[2:, 2:]
    )
    return out


def _inferno_colormap(gray_u8: np.ndarray) -> np.ndarray:
    """Pure-NumPy Inferno-like perceptual heatmap LUT (H, W) uint8 -> (H, W, 3) uint8."""
    stops_x = np.array([0, 32, 64, 96, 128, 160, 192, 224, 255], dtype=np.float32)
    stops_rgb = np.array([
        [0, 0, 4],
        [31, 12, 72],
        [85, 15, 109],
        [136, 34, 106],
        [186, 54, 85],
        [227, 89, 51],
        [249, 140, 10],
        [249, 201, 50],
        [252, 255, 164],
    ], dtype=np.float32)
    lut = np.zeros((256, 3), dtype=np.uint8)
    xs = np.arange(256, dtype=np.float32)
    for ch in range(3):
        lut[:, ch] = np.clip(np.rint(np.interp(xs, stops_x, stops_rgb[:, ch])), 0, 255).astype(np.uint8)
    return lut[gray_u8]


def default_finish_mode(name: str, visible: bool = True, base_mode: str = "align_restore") -> str:
    """Choose a safe default finish mode for a layer when not explicitly overridden in config."""
    if not visible or name in DEFAULT_KEEP_EXACT:
        return "keep"
    low = name.lower()
    if any(tok in low for tok in ("closed", "pout", "blush", "shadow", "highlight", "translucent", "透过刘海")):
        return "keep"
    # Hand-drawn eyes extracted directly from master_front are already pixel-exact
    if low.startswith("eye_"):
        return "keep"
    return base_mode


def find_integer_shift(
    tile: np.ndarray,
    ref_crop: np.ndarray,
    clear_crop: np.ndarray,
    left_in_crop: int,
    top_in_crop: int,
    radius: int,
) -> tuple[tuple[int, int], str]:
    """Score bounded integer translations on high-opacity unobstructed samples."""
    ys, xs = np.nonzero(tile[:, :, 3] >= 248)
    if len(xs) < 48:
        return (0, 0), "too_few_samples"
    if len(xs) > 2048:
        idx = np.linspace(0, len(xs) - 1, 2048, dtype=int)
        ys, xs = ys[idx], xs[idx]
    colors = tile[ys, xs, :3].astype(np.int16)
    if float(np.max(colors.std(axis=0))) < 5.0:
        return (0, 0), "flat"

    th, tw = tile.shape[:2]
    rh, rw = ref_crop.shape[:2]
    x_abs = xs + left_in_crop
    y_abs = ys + top_in_crop

    if (
        (x_abs < 0).any()
        or (y_abs < 0).any()
        or (x_abs >= rw).any()
        or (y_abs >= rh).any()
    ):
        return (0, 0), "out_of_bounds"

    if float(clear_crop[y_abs, x_abs].mean()) < 0.55:
        return (0, 0), "occluded"

    def score(dx: int, dy: int) -> float:
        vis = clear_crop[y_abs + dy, x_abs + dx]
        err = np.abs(ref_crop[y_abs + dy, x_abs + dx, :3].astype(np.int16) - colors).mean(axis=1)
        return float(np.where(vis, np.minimum(err, 48.0), 48.0).mean())

    baseline = score(0, 0)
    if baseline < 1.0:
        return (0, 0), "already_aligned"

    dy_lo = max(-top_in_crop, -radius)
    dy_hi = min(rh - top_in_crop - th, radius)
    dx_lo = max(-left_in_crop, -radius)
    dx_hi = min(rw - left_in_crop - tw, radius)
    if dy_lo > dy_hi or dx_lo > dx_hi:
        return (0, 0), "no_room"

    scores = sorted(
        (score(dx, dy), dx, dy)
        for dy in range(dy_lo, dy_hi + 1)
        for dx in range(dx_lo, dx_hi + 1)
    )
    best, best_dx, best_dy = scores[0]
    if baseline - best < max(1.0, baseline * 0.15) or best > 22.0:
        return (0, 0), "weak_match"
    if any(val - best < 0.5 and (u, v) != (best_dx, best_dy) for val, u, v in scores):
        return (0, 0), "ambiguous"
    return (best_dx, best_dy), "aligned"


class LayerFitter:
    """Front-to-back alignment & safe interior RGB restoration against `master_front.png`."""

    def __init__(
        self,
        master_im: Image.Image,
        radius: int | None = None,
        max_delta: int = 24,
    ) -> None:
        self.source = np.asarray(master_im.convert("RGBA"), dtype=np.uint8)
        self.h, self.w = self.source.shape[:2]
        self.clear = self.source[:, :, 3] >= 250
        self.radius = int(radius) if radius is not None else min(8, max(2, round(max(self.w, self.h) / 384)))
        self.max_delta = int(max_delta)
        self.report: dict[str, dict[str, Any]] = {}

    def process(
        self,
        name: str,
        mode: str,
        tile_im: Image.Image,
        left: int,
        top: int,
        visible: bool = True,
    ) -> tuple[Image.Image, int, int]:
        if mode not in FIT_MODES:
            raise ValueError(f"{name}: unknown finish mode {mode!r}, expected one of {FIT_MODES}")
        info: dict[str, Any] = {
            "mode": mode,
            "shift": [0, 0],
            "restored_pixels": 0,
            "opaque_pixels": 0,
        }
        self.report[name] = info
        if not visible:
            info["status"] = "hidden_or_alternate"
            return tile_im, left, top

        rgba = np.asarray(tile_im.convert("RGBA"), dtype=np.uint8)
        th, tw = rgba.shape[:2]
        info["opaque_pixels"] = int((rgba[:, :, 3] >= 248).sum())

        if mode in ("align", "align_restore"):
            shift, info["status"] = find_integer_shift(
                rgba, self.source, self.clear, left, top, self.radius
            )
            info["shift"] = [int(shift[0]), int(shift[1])]
            left += int(shift[0])
            top += int(shift[1])
        else:
            info["status"] = "position_kept"

        # Clamp overlapping slice with master canvas
        x0 = max(0, left)
        y0 = max(0, top)
        x1 = min(self.w, left + tw)
        y1 = min(self.h, top + th)
        if x1 <= x0 or y1 <= y0:
            info["status"] = "outside_canvas"
            return tile_im, left, top

        sx0, sy0 = x0 - left, y0 - top
        sx1, sy1 = sx0 + (x1 - x0), sy0 + (y1 - y0)
        sub_rgba = rgba[sy0:sy1, sx0:sx1]

        if mode in ("restore", "align_restore"):
            ref_rgb = self.source[y0:y1, x0:x1, :3]
            delta = np.abs(sub_rgba[:, :, :3].astype(np.int16) - ref_rgb.astype(np.int16)).max(axis=2)
            # Only restore strictly interior (3x3 eroded), opaque, unobstructed pixels near reference color
            safe = self.clear[y0:y1, x0:x1] & (sub_rgba[:, :, 3] == 255) & (delta <= self.max_delta)
            interior = _erode3x3(safe)
            replace = interior & (delta > 0)
            n_rest = int(replace.sum())
            info["restored_pixels"] = n_rest
            if n_rest > 0:
                out_rgba = rgba.copy()
                out_sub = out_rgba[sy0:sy1, sx0:sx1]
                out_sub[replace, :3] = ref_rgb[replace]
                rgba = out_rgba
                tile_im = Image.fromarray(rgba, "RGBA")

        # Mark any non-transparent pixels in this layer as occluding layers behind it
        self.clear[y0:y1, x0:x1] &= rgba[sy0:sy1, sx0:sx1, 3] == 0
        return tile_im, left, top


def build_diff_heatmap(
    master_im: Image.Image,
    layers_bottom_to_top: list[tuple[str, Image.Image, int, int, bool]],
    out_plate_path: Path,
    mae_limit: float = 8.0,
) -> dict[str, Any]:
    """Composite visible layers against master_front and emit 5x amplified diff heatmap + visible MAE ranking."""
    w, h = master_im.size
    ref_rgba = master_im.convert("RGBA")
    bg_color = (226, 230, 236, 255)
    ref_bg = Image.new("RGBA", (w, h), bg_color)
    ref_bg.alpha_composite(ref_rgba)
    ref_rgb = np.asarray(ref_bg.convert("RGB"), dtype=np.float32)

    comp = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    owners = np.zeros((h, w), dtype=np.int32)
    visible_names: list[str] = []

    for name, im, left, top, visible in layers_bottom_to_top:
        if not visible:
            continue
        idx = len(visible_names) + 1
        visible_names.append(name)
        rgba_im = im.convert("RGBA")
        comp.alpha_composite(rgba_im, (left, top))
        arr = np.asarray(rgba_im, dtype=np.uint8)
        x0, y0 = max(0, left), max(0, top)
        x1, y1 = min(w, left + rgba_im.width), min(h, top + rgba_im.height)
        if x1 > x0 and y1 > y0:
            sub_a = arr[y0 - top : y1 - top, x0 - left : x1 - left, 3]
            owners[y0:y1, x0:x1][sub_a > 24] = idx

    comp_bg = Image.new("RGBA", (w, h), bg_color)
    comp_bg.alpha_composite(comp)
    comp_rgb = np.asarray(comp_bg.convert("RGB"), dtype=np.float32)

    diff = np.abs(ref_rgb - comp_rgb)
    diff_max = diff.max(axis=2)
    diff_mean = diff.mean(axis=2)

    fg_mask = (np.asarray(ref_rgba)[:, :, 3] > 20) | (np.asarray(comp)[:, :, 3] > 20)
    head_mask = fg_mask.copy()
    head_mask[int(h * 0.30) :, :] = False

    global_mae = float(diff_mean.mean())
    fg_mae = float(diff_mean[fg_mask].mean()) if fg_mask.any() else 0.0
    head_mae = float(diff_mean[head_mask].mean()) if head_mask.any() else 0.0
    pct_le8 = float((diff_max <= 8.0).mean() * 100.0)
    fg_pct_le10 = float((diff_max[fg_mask] <= 10.0).mean() * 100.0) if fg_mask.any() else 100.0

    # Per-layer visible region MAE ranking
    ids = owners.ravel()
    counts = np.bincount(ids, minlength=len(visible_names) + 1)
    totals = np.bincount(ids, weights=diff_mean.ravel(), minlength=len(visible_names) + 1)
    regions: list[dict[str, Any]] = []
    for idx, nm in enumerate(visible_names, 1):
        if counts[idx] > 0:
            regions.append({
                "name": nm,
                "visible_pixels": int(counts[idx]),
                "mae": round(float(totals[idx] / counts[idx]), 3),
            })
    regions.sort(key=lambda r: -r["mae"])

    # Build 3-panel visual QA sheet: Master | Rest Composite | 5x Inferno Heatmap
    amp = np.clip(diff_max * 5.0, 0, 255).astype(np.uint8)
    heat_rgb = Image.fromarray(_inferno_colormap(amp), "RGB")

    tile_w = 540
    tile_h = max(360, int(round(tile_w * h / max(1, w))))
    plate = Image.new("RGB", (tile_w * 3, tile_h + 40), (242, 240, 236))
    plate.paste(ref_bg.convert("RGB").resize((tile_w, tile_h), Image.Resampling.LANCZOS), (0, 0))
    plate.paste(comp_bg.convert("RGB").resize((tile_w, tile_h), Image.Resampling.LANCZOS), (tile_w, 0))
    plate.paste(heat_rgb.resize((tile_w, tile_h), Image.Resampling.LANCZOS), (tile_w * 2, 0))
    draw = ImageDraw.Draw(plate)
    draw.text((12, tile_h + 10), "Master Front (Reference)", fill=(25, 25, 25))
    draw.text((tile_w + 12, tile_h + 10), f"Rest Composite ({len(visible_names)} visible layers)", fill=(25, 25, 25))
    draw.text(
        (tile_w * 2 + 12, tile_h + 10),
        f"5x Diff Heatmap (global={global_mae:.2f} | fg={fg_mae:.2f} | head={head_mae:.2f} | fg<=10:{fg_pct_le10:.1f}%)",
        fill=(25, 25, 25),
    )
    out_plate_path.parent.mkdir(parents=True, exist_ok=True)
    plate.save(out_plate_path, quality=93)

    return {
        "global_mae": round(global_mae, 3),
        "fg_mae": round(fg_mae, 3),
        "head_mae": round(head_mae, 3),
        "pct_pixels_le8": round(pct_le8, 2),
        "fg_pct_le10": round(fg_pct_le10, 2),
        "mae_gate_passed": global_mae <= mae_limit,
        "heatmap_path": str(out_plate_path),
        "visible_regions": regions,
    }


def fit_configured_layers(
    cfg: dict[str, Any],
    out_dir: Path | None = None,
    save_fitted_pngs: bool = True,
) -> tuple[list[tuple[str, Image.Image, int, int, int, bool, str]], dict[str, Any]]:
    """Run front-to-back alignment & RGB restoration on all configured PSD layers.

    Returns:
      - ordered bottom-to-top list of (name, image, left, top, opacity, visible, blend_mode)
      - summary report dict (including before/after 5x diff metrics)
    """
    mf_str = cfg.get("paths", {}).get("master_front")
    mf_path = resolve_path(mf_str, WORKSPACE_ROOT) if mf_str else None
    if not mf_path or not mf_path.exists():
        raise FileNotFoundError(f"master_front.png required for layer_fit: {mf_str}")

    master_im = Image.open(mf_path).convert("RGBA")
    fit_cfg = cfg.get("layer_fit", {})
    default_mode = str(fit_cfg.get("default_mode", "align_restore"))
    overrides: dict[str, str] = fit_cfg.get("overrides", {})
    radius = fit_cfg.get("search_radius")
    max_delta = int(fit_cfg.get("max_color_delta", 24))

    parts_dir = Path(cfg["paths"]["parts_dir"]) if cfg["paths"].get("parts_dir") else None
    entries: list[tuple[int, int, dict[str, Any]]] = []
    for idx, item in enumerate(cfg.get("psd_layers", [])):
        entries.append((int(item.get("draw_order", idx * 10)), idx, item))
    entries.sort(key=lambda t: (t[0], t[1]))

    rest_hidden_defaults = {
        "cheek_blush", "eye_L_closed", "eye_R_closed",
        "mouth_cavity", "mouth_tongue", "mouth_teeth", "mouth_lip_open", "mouth_pout",
    }
    raw_layers: list[tuple[str, Image.Image, int, int, int, bool, str]] = []
    for _, _, item in entries:
        p = Path(item["path"])
        if not p.is_absolute() and parts_dir:
            p = (parts_dir / p).resolve()
        if not p.exists():
            raise FileNotFoundError(f"Layer PNG missing for '{item['name']}': {p}")
        vis_cfg = item.get("visible")
        is_vis = bool(vis_cfg) if vis_cfg is not None else (item["name"] not in rest_hidden_defaults)
        raw_layers.append((
            item["name"],
            Image.open(p).convert("RGBA"),
            int(item.get("left", 0)),
            int(item.get("top", 0)),
            int(item.get("opacity", 255)),
            is_vis,
            str(item.get("blend_mode", "normal")),
        ))

    target_dir = out_dir or (Path(cfg["paths"]["output_dir"]) / "layer_fit")
    target_dir.mkdir(parents=True, exist_ok=True)

    before_metrics = build_diff_heatmap(
        master_im,
        [(n, im, l, t, v) for n, im, l, t, _, v, _ in raw_layers],
        target_dir / "diff_5x_before.jpg",
    )

    fitter = LayerFitter(master_im, radius=radius, max_delta=max_delta)
    fitted_rev: list[tuple[str, Image.Image, int, int, int, bool, str]] = []
    for name, im, left, top, opacity, visible, blend in reversed(raw_layers):
        mode = overrides.get(name, default_finish_mode(name, visible=visible, base_mode=default_mode))
        out_im, new_left, new_top = fitter.process(name, mode, im, left, top, visible=visible)
        fitted_rev.append((name, out_im, new_left, new_top, opacity, visible, blend))

    fitted = list(reversed(fitted_rev))

    if save_fitted_pngs:
        png_dir = target_dir / "fitted_parts"
        png_dir.mkdir(parents=True, exist_ok=True)
        coords: dict[str, dict[str, int]] = {}
        for name, im, left, top, _, _, _ in fitted:
            im.save(png_dir / f"{name}.png")
            coords[name] = {"left": left, "top": top, "w": im.width, "h": im.height}
        write_json(target_dir / "fitted_coords.json", coords)

    after_metrics = build_diff_heatmap(
        master_im,
        [(n, im, l, t, v) for n, im, l, t, _, v, _ in fitted],
        target_dir / "diff_5x_after.jpg",
    )

    total_restored = sum(v["restored_pixels"] for v in fitter.report.values())
    aligned_layers = {k: v["shift"] for k, v in fitter.report.items() if v["shift"] != [0, 0]}
    summary = {
        "master_front": str(mf_path),
        "default_mode": default_mode,
        "search_radius": fitter.radius,
        "max_color_delta": max_delta,
        "total_restored_pixels": total_restored,
        "aligned_layers": aligned_layers,
        "before": before_metrics,
        "after": after_metrics,
        "layers": fitter.report,
    }
    write_json(target_dir / "layer_fit_report.json", summary)
    return fitted, summary
