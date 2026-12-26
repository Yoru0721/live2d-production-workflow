"""Pre-rigging 4-Gate Hair Split Verification Suite (Phase A Commercial Depth).

Validates a multi-depth Live2D hair split BEFORE running PSD2Live rigging:
  Gate 1: Raw Native-RGBA sheet integrity (`rigkit` lossless PNG, native alpha, canvas lock)
  Gate 2: Open cut-edge / blunt-stub detector (catches flat unstroked scissor cuts on hair)
  Gate 3: 0-degree static reconstruction accuracy vs master_front.png (MAE, Hair IoU, Diff)
  Gate 4: Pre-rigging 2.5D multi-depth parallax head-turn & hair-swing stress test (Yaw +/-28deg)
          measuring exposed silhouette gaps and comparing against a baseline (e.g. v3.5).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


def _dilate(mask: np.ndarray, iterations: int = 1, ksize: int = 3) -> np.ndarray:
    im = Image.fromarray((mask.astype(np.uint8) * 255), "L")
    for _ in range(iterations):
        im = im.filter(ImageFilter.MaxFilter(ksize))
    return np.asarray(im) > 127


def _erode(mask: np.ndarray, iterations: int = 1, ksize: int = 3) -> np.ndarray:
    im = Image.fromarray((mask.astype(np.uint8) * 255), "L")
    for _ in range(iterations):
        im = im.filter(ImageFilter.MinFilter(ksize))
    return np.asarray(im) > 127


def _fill_holes(mask: np.ndarray) -> np.ndarray:
    """Pure numpy/PIL binary fill holes via exterior flood fill from border."""
    h, w = mask.shape
    padded = np.zeros((h + 2, w + 2), dtype=bool)
    padded[1:-1, 1:-1] = mask
    # BFS over ~padded starting from (0, 0)
    exterior = np.zeros_like(padded)
    exterior[0, 0] = True
    frontier = [(0, 0)]
    while frontier:
        nxt = []
        for y, x in frontier:
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < h + 2 and 0 <= nx < w + 2 and not padded[ny, nx] and not exterior[ny, nx]:
                    exterior[ny, nx] = True
                    nxt.append((ny, nx))
        frontier = nxt
    return ~exterior[1:-1, 1:-1]


def _filter_small_components(mask: np.ndarray, min_px: int = 4) -> np.ndarray:
    """Keep 4-connected components with at least min_px pixels."""
    h, w = mask.shape
    visited = np.zeros_like(mask)
    out = np.zeros_like(mask)
    ys, xs = np.where(mask)
    for y0, x0 in zip(ys, xs):
        if visited[y0, x0]:
            continue
        comp = [(int(y0), int(x0))]
        visited[y0, x0] = True
        head = 0
        while head < len(comp):
            y, x = comp[head]
            head += 1
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not visited[ny, nx]:
                    visited[ny, nx] = True
                    comp.append((ny, nx))
        if len(comp) >= min_px:
            for y, x in comp:
                out[y, x] = True
    return out


def _load_font(size: int, bold: bool = True) -> ImageFont.ImageFont:
    candidates = (
        [r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf"]
        if bold
        else [r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf"]
    )
    for fp in candidates:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return ImageFont.load_default()


def alpha_composite_blend(
    base_rgba: np.ndarray,
    over_rgba: np.ndarray,
    blend_mode: str = "normal",
    opacity: float = 1.0,
    clip_mask: np.ndarray | None = None,
) -> np.ndarray:
    """Composite over_rgba onto base_rgba (both HxWx4 float32 in [0,1]) with normal or multiply blend."""
    out = base_rgba.copy()
    sa = over_rgba[..., 3:4] * float(opacity)
    if clip_mask is not None:
        sa = sa * clip_mask[..., None]
    da = out[..., 3:4]
    sc = over_rgba[..., :3]
    dc = out[..., :3]

    if blend_mode == "multiply":
        blended_rgb = dc * sc
    else:
        blended_rgb = sc

    # Porter-Duff source-over with blend function B(Cb, Cs)
    out_a = sa + da * (1.0 - sa)
    safe_a = np.where(out_a > 1e-6, out_a, 1.0)
    out_rgb = (
        sa * (1.0 - da) * sc
        + sa * da * blended_rgb
        + (1.0 - sa) * da * dc
    ) / safe_a
    out[..., :3] = np.where(out_a > 1e-6, np.clip(out_rgb, 0.0, 1.0), 0.0)
    out[..., 3:4] = np.clip(out_a, 0.0, 1.0)
    return out


def detect_blunt_cut_edges(rgba_u8: np.ndarray, bright_lum_thresh: float = 160.0) -> dict[str, Any]:
    """Gate 2: Detect straight horizontal/vertical unstroked scissor cuts on a hair part.

    Natural anime hair strands terminate in dark lineart (low luminance near the alpha edge)
    or sharp curved tips. A blunt scissor cut leaves a contiguous run of bright interior
    hair pixels immediately bordering alpha == 0 along a flat row or column.
    """
    a = rgba_u8[..., 3]
    fg = a >= 128
    if int(fg.sum()) == 0:
        return {"blunt_edge_px": 0, "max_flat_run": 0, "blunt_mask": np.zeros_like(fg)}

    # Border pixels: foreground pixels with at least one transparent neighbor
    eroded = _erode(fg, iterations=1)
    border = fg & (~eroded)

    # Check if there is dark lineart within a 3px inner neighborhood of each border pixel
    rgb = rgba_u8[..., :3].astype(np.float32)
    lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
    # Dark stroke pixel: solid foreground with low luminance (anime outline)
    is_stroke = (a >= 90) & (lum < bright_lum_thresh)
    near_stroke = _dilate(is_stroke, iterations=3)

    unstroked_border = border & (~near_stroke)

    # Specifically flag flat horizontal or vertical runs of unstroked border >= 12 px
    blunt_mask = np.zeros_like(fg)
    max_flat_run = 0

    ys, xs = np.where(unstroked_border)
    if len(ys) > 0:
        # 3-row vertical dilation
        h_dil = unstroked_border.copy()
        h_dil[1:, :] |= unstroked_border[:-1, :]
        h_dil[:-1, :] |= unstroked_border[1:, :]
        for y in np.unique(ys):
            row = h_dil[y]
            padded = np.concatenate(([False], row, [False]))
            starts = np.where(padded[1:] & (~padded[:-1]))[0]
            ends = np.where((~padded[1:]) & padded[:-1])[0]
            for s, e in zip(starts, ends):
                run_len = int(e - s)
                if run_len >= 12:
                    band = unstroked_border[max(0, y - 1):min(fg.shape[0], y + 2), s:e]
                    if int(band.sum()) >= 10:
                        max_flat_run = max(max_flat_run, run_len)
                        blunt_mask[max(0, y - 1):min(fg.shape[0], y + 2), s:e] |= band

        # 3-col horizontal dilation
        v_dil = unstroked_border.copy()
        v_dil[:, 1:] |= unstroked_border[:, :-1]
        v_dil[:, :-1] |= unstroked_border[:, 1:]
        for x in np.unique(xs):
            col = v_dil[:, x]
            padded = np.concatenate(([False], col, [False]))
            starts = np.where(padded[1:] & (~padded[:-1]))[0]
            ends = np.where((~padded[1:]) & padded[:-1])[0]
            for s, e in zip(starts, ends):
                run_len = int(e - s)
                if run_len >= 14:
                    band = unstroked_border[s:e, max(0, x - 1):min(fg.shape[1], x + 2)]
                    if int(band.sum()) >= 12:
                        max_flat_run = max(max_flat_run, run_len)
                        blunt_mask[s:e, max(0, x - 1):min(fg.shape[1], x + 2)] |= band

    return {
        "unstroked_border_px": int(unstroked_border.sum()),
        "blunt_edge_px": int(blunt_mask.sum()),
        "max_flat_run": int(max_flat_run),
        "blunt_mask": blunt_mask,
    }


def detect_duplicate_hair_layers(
    hair_masks: dict[str, np.ndarray],
    max_iou: float = 0.35,
    allowed_pairs: set[tuple[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """Gate 2b: Detect accidental duplicate hair parts extracted across different depth layers.

    Flags any pair of distinct hair parts whose foreground pixel IoU exceeds `max_iou`
    (ignoring intentional crown-to-back-hair overlap like `hair_crown_back` vs `back_hair`).
    """
    allowed = allowed_pairs or {("back_hair", "hair_crown_back"), ("hair_crown_back", "back_hair")}
    names = sorted(hair_masks.keys())
    dups: list[dict[str, Any]] = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a_nm, b_nm = names[i], names[j]
            if (a_nm, b_nm) in allowed:
                continue
            ma = hair_masks[a_nm]
            mb = hair_masks[b_nm]
            inter = int((ma & mb).sum())
            union = int((ma | mb).sum())
            iou = float(inter) / max(1, union)
            if iou > max_iou:
                dups.append({
                    "layer_a": a_nm,
                    "layer_b": b_nm,
                    "iou": round(iou, 4),
                    "inter_px": inter,
                    "a_px": int(ma.sum()),
                    "b_px": int(mb.sum()),
                })
    return dups


def _shift_layer(
    arr: np.ndarray,
    dx: float,
    dy: float,
    scale_x: float = 1.0,
    pivot_x: float = 864.0,
    pivot_y: float = 520.0,
) -> np.ndarray:
    """Fast bilinear 2.5D shift + horizontal foreshortening around (pivot_x, pivot_y)."""
    if abs(dx) < 1e-3 and abs(dy) < 1e-3 and abs(scale_x - 1.0) < 1e-4:
        return arr
    h, w = arr.shape[:2]
    im = Image.fromarray((np.clip(arr, 0, 1) * 255.0).astype(np.uint8), "RGBA")
    # PIL affine maps output (x, y) -> input (a*x + b*y + c, d*x + e*y + f)
    inv_sx = 1.0 / max(scale_x, 0.5)
    c = pivot_x - inv_sx * (pivot_x + dx)
    f = -dy
    warped = im.transform(
        (w, h),
        Image.Transform.AFFINE,
        (inv_sx, 0.0, c, 0.0, 1.0, f),
        resample=Image.Resampling.BILINEAR,
    )
    return np.asarray(warped, dtype=np.float32) / 255.0


@dataclass
class LayerSpec:
    name: str
    rgba: np.ndarray  # full-crop HxWx4 float32 [0..1]
    draw_order: int
    depth_z: float  # -0.5 back_hair .. +1.0 front bangs
    blend_mode: str = "normal"
    opacity: float = 1.0
    clip_to: str | None = None
    sway_gain: float = 0.0  # how much it sways under hair physics swing
    is_hair: bool = False


def render_pose(
    layers: list[LayerSpec],
    yaw_deg: float = 0.0,
    pitch_deg: float = 0.0,
    sway_px: float = 0.0,
    pivot_xy: tuple[float, float] = (484.0, 460.0),
) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Render a synthetic 2.5D head-turn / hair-sway pose from ordered LayerSpecs."""
    h, w = layers[0].rgba.shape[:2]
    canvas = np.zeros((h, w, 4), dtype=np.float32)
    warped_alpha: dict[str, np.ndarray] = {}

    yaw_rad = np.deg2rad(yaw_deg)
    pitch_rad = np.deg2rad(pitch_deg)
    # Realistic Live2D horizontal parallax scale (at +/-28 deg, depth diff 1.0 -> ~42px shift)
    parallax_x = float(np.sin(yaw_rad)) * 90.0
    parallax_y = float(np.sin(pitch_rad)) * 65.0
    # Subtle foreshortening on front face/bangs during large yaw
    cos_yaw = float(np.cos(yaw_rad * 0.65))

    ordered = sorted(layers, key=lambda l: l.draw_order)
    for ly in ordered:
        dx = ly.depth_z * parallax_x + ly.sway_gain * sway_px
        dy = ly.depth_z * parallax_y
        sx = 1.0 - (1.0 - cos_yaw) * max(0.0, ly.depth_z) * 0.35
        warped = _shift_layer(ly.rgba, dx=dx, dy=dy, scale_x=sx, pivot_x=pivot_xy[0], pivot_y=pivot_xy[1])
        warped_alpha[ly.name] = warped[..., 3]
        cmask = warped_alpha.get(ly.clip_to) if ly.clip_to else None
        canvas = alpha_composite_blend(
            canvas,
            warped,
            blend_mode=ly.blend_mode,
            opacity=ly.opacity,
            clip_mask=cmask,
        )
    return canvas, warped_alpha


def measure_interior_head_gaps(composite_rgba: np.ndarray, head_roi: tuple[int, int, int, int]) -> dict[str, Any]:
    """Detect exposed transparent interior holes (e.g. forehead/temple/cheek/ear gaps) inside head silhouette."""
    x0, y0, x1, y1 = head_roi
    sub = composite_rgba[y0:y1, x0:x1, 3]
    fg = sub >= 0.45
    filled = _fill_holes(fg)
    holes = filled & (~fg)
    real_holes = _filter_small_components(holes, min_px=4)
    return {
        "gap_px": int(real_holes.sum()),
        "gap_mask": real_holes,
    }


def make_checker_tile(w: int, h: int) -> Image.Image:
    """Split dark-slate (left) / light-checkerboard (right) backdrop for white & dark hair inspection."""
    bg = Image.new("RGBA", (w, h), (44, 49, 60, 255))
    d = ImageDraw.Draw(bg)
    cell = 14
    for y in range(0, h, cell):
        for x in range(w // 2, w, cell):
            c = (228, 232, 238, 255) if ((x // cell + y // cell) % 2 == 0) else (200, 206, 214, 255)
            d.rectangle([x, y, x + cell - 1, y + cell - 1], fill=c)
    d.line([(w // 2, 0), (w // 2, h)], fill=(120, 130, 148, 255), width=1)
    return bg


def render_hair_exploded_atlas(
    hair_entries: list[tuple[str, int, np.ndarray, dict[str, Any]]],
    out_path: Path,
) -> Path:
    """Render numbered exploded atlas of all Phase A hair layers with blunt-cut annotations."""
    f_title = _load_font(18, bold=True)
    f_sub = _load_font(13, bold=False)

    cols = 4
    rows = (len(hair_entries) + cols - 1) // cols
    tw, th = 380, 440
    hdr_h = 56
    pad = 14

    W = pad + cols * (tw + pad)
    H = 62 + rows * (th + hdr_h + pad) + pad
    sheet = Image.new("RGBA", (W, H), (22, 25, 32, 255))
    draw = ImageDraw.Draw(sheet)
    draw.text(
        (pad, 14),
        f"Phase A Hair Exploded Sign-Off Atlas ({len(hair_entries)} hair/shadow/overlay layers) | Red = blunt unstroked cut",
        font=_load_font(22, bold=True),
        fill=(242, 246, 255, 255),
    )

    for idx, (name, z_order, rgba_u8, blunt_info) in enumerate(hair_entries):
        r, c = divmod(idx, cols)
        x0 = pad + c * (tw + pad)
        y0 = 62 + r * (th + hdr_h + pad)

        # Header box
        draw.rectangle([x0, y0, x0 + tw, y0 + hdr_h], fill=(35, 40, 52, 255))
        blunt_px = blunt_info.get("blunt_edge_px", 0)
        max_run = blunt_info.get("max_flat_run", 0)
        status_col = (110, 231, 183, 255) if blunt_px == 0 else (251, 113, 133, 255)
        draw.text((x0 + 8, y0 + 6), f"#{idx + 1:02d}  {name}  (z={z_order})", font=f_title, fill=(245, 248, 255, 255))
        draw.text(
            (x0 + 8, y0 + 30),
            f"blunt_cut={blunt_px}px  max_flat_run={max_run}px  fg={(rgba_u8[...,3]>10).sum():,}px",
            font=f_sub,
            fill=status_col,
        )

        # Tile image with optional red blunt-cut highlight
        vis = rgba_u8.copy()
        bmask = blunt_info.get("blunt_mask")
        if bmask is not None and int(bmask.sum()) > 0:
            dil = _dilate(bmask, iterations=2)
            vis[dil] = [255, 40, 60, 255]

        # Crop tightly around foreground with 24px margin for clear inspection
        ys, xs = np.where(vis[..., 3] > 10)
        tile_bg = make_checker_tile(tw, th)
        if len(xs) > 0:
            pad_c = 24
            cx0 = max(0, int(xs.min()) - pad_c)
            cy0 = max(0, int(ys.min()) - pad_c)
            cx1 = min(vis.shape[1], int(xs.max()) + pad_c)
            cy1 = min(vis.shape[0], int(ys.max()) + pad_c)
            crop = Image.fromarray(vis[cy0:cy1, cx0:cx1], "RGBA")
            scale = min((tw - 16) / max(1, crop.width), (th - 16) / max(1, crop.height), 2.5)
            nw, nh = max(1, int(crop.width * scale)), max(1, int(crop.height * scale))
            resized = crop.resize((nw, nh), Image.Resampling.LANCZOS)
            tile_bg.alpha_composite(resized, ((tw - nw) // 2, (th - nh) // 2))
        sheet.paste(tile_bg, (x0, y0 + hdr_h))
        draw.rectangle([x0, y0, x0 + tw, y0 + hdr_h + th], outline=(80, 90, 110, 255), width=1)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)
    return out_path
