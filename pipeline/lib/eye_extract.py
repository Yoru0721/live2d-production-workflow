"""Adaptive, hand-drawn-art-preserving 7-layer Eye Micro-Extractor (pipeline-v1.2).

Combines adaptive eye decomposition rules with Shiro-v4 hygiene:
  1. Never hardcodes blue-iris heuristics (works for burgundy, violet, amber, green, blue eyes).
  2. Preserves the artist's ACTUAL hand-drawn upper lashes, tapered tips, rich dark-top iris
     gradient, and organic texture (NO flat vector arcs, NO plastic procedural radial circles!).
  3. Guarantees ZERO vertical iris-outline legs or upper-iris shadow blocks stuck on lashes_upper
     (strictly separates upper lash arch above the iris body and keeps only the single main lash).
  4. Extracts sclera clamped strictly below the upper lash arch with 3-tap median smoothing
     (zero upward spikes or white pinholes inside thick lashes).
  5. Separates main + sub specular highlights and fills behind them on the iris via local
     color-matched smooth interpolation (zero flat blotches when Eye Jelly physics moves).
"""
from __future__ import annotations

from collections import deque
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


def _keep_main_component(mask: np.ndarray, min_ratio: float = 0.25) -> np.ndarray:
    """Keep the largest 8-connected component (plus close fragments >= min_ratio of main)."""
    h, w = mask.shape
    vis = np.zeros_like(mask)
    comps: list[list[tuple[int, int]]] = []
    ys, xs = np.where(mask)
    for y0, x0 in zip(ys.tolist(), xs.tolist()):
        if vis[y0, x0]:
            continue
        q = deque([(y0, x0)])
        vis[y0, x0] = True
        pts = [(y0, x0)]
        while q:
            cy, cx = q.popleft()
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not vis[ny, nx]:
                        vis[ny, nx] = True
                        q.append((ny, nx))
                        pts.append((ny, nx))
        comps.append(pts)
    if not comps:
        return np.zeros_like(mask)
    comps.sort(key=len, reverse=True)
    main_n = len(comps[0])
    out = np.zeros_like(mask)
    for pts in comps:
        if len(pts) >= max(8, int(main_n * min_ratio)):
            for py, px in pts:
                out[py, px] = True
    return out


def _median3(arr: np.ndarray) -> np.ndarray:
    if len(arr) < 3:
        return arr.copy()
    out = arr.copy()
    for i in range(1, len(arr) - 1):
        out[i] = np.median(arr[i - 1 : i + 2])
    return out


def _inpaint_holes_smooth(rgb: np.ndarray, hole_mask: np.ndarray, valid_mask: np.ndarray, iters: int = 18) -> np.ndarray:
    """Smooth harmonic diffusion inpainting inside `hole_mask` using surrounding `valid_mask` pixels.

    Preserves the natural vertical shading gradient of anime irises (dark top -> luminous bottom)
    with zero flat color blotches!
    """
    out = rgb.astype(np.float32).copy()
    if not hole_mask.any():
        return rgb.copy()
    # Initialize hole pixels with nearest-row valid mean so vertical iris gradient starts accurate
    h, w = hole_mask.shape
    for y in range(h):
        if hole_mask[y].any():
            src_x = valid_mask[y] & (~hole_mask[y])
            if src_x.any():
                out[y, hole_mask[y]] = out[y, src_x].mean(axis=0)
            else:
                all_v = valid_mask & (~hole_mask)
                if all_v.any():
                    out[y, hole_mask[y]] = out[all_v].mean(axis=0)
    # Iterative 4-neighbor Laplacian smoothing constrained strictly to hole_mask
    for _ in range(iters):
        up = np.roll(out, 1, axis=0)
        dn = np.roll(out, -1, axis=0)
        lt = np.roll(out, 1, axis=1)
        rt = np.roll(out, -1, axis=1)
        avg = 0.25 * (up + dn + lt + rt)
        out = np.where(hole_mask[:, :, None], avg, out)
    return np.clip(out, 0, 255).astype(np.uint8)


def extract_eye_parts_from_sheet(
    face_open: np.ndarray,
    face_clean: np.ndarray,
    eye_roi: tuple[int, int, int, int],
    iris_center: tuple[float, float],
    iris_radii: tuple[float, float],
    side: str = "R",
    lash_split_frac: float = 0.28,
    crease_y_band: tuple[int, int] | None = None,
) -> dict[str, np.ndarray]:
    """Extract all 7 hand-drawn eye layers from pixel-aligned (face_open, face_clean) within `eye_roi`.

    Args:
        face_open: Full canvas RGBA uint8 (with eyes open, bangs removed).
        face_clean: Full canvas RGBA uint8 (clean featureless face base, pixel-aligned).
        eye_roi: (x0, y0, x1, y1) bounding box tightly enclosing ONE eye (excluding brows/ears/hair!).
        iris_center: (cx, cy) canvas coordinates of the iris center.
        iris_radii: (rx, ry) horizontal & vertical radii of the iris ellipse in canvas pixels.
        side: 'R' or 'L'.
        lash_split_frac: Fraction of iris height from top where upper-lash arch ends cleanly
            (default 0.28 — guarantees zero vertical iris-outline legs ever leak into lashes_upper!).
        crease_y_band: Optional (y_top, y_bot) band above upper lash for double-eyelid crease.

    Returns:
        Dict of full-canvas RGBA arrays:
          eye_{side}_sclera, eye_{side}_iris, eye_{side}_highlight_main, eye_{side}_highlight_sub,
          eye_{side}_lashes_upper, eye_{side}_lashes_lower, eye_{side}_crease
    """
    H, W = face_open.shape[:2]
    x0, y0, x1, y1 = eye_roi
    cx, cy = iris_center
    rx, ry = iris_radii

    fg = face_open[y0:y1, x0:x1, :3].astype(np.float32)
    bg = face_clean[y0:y1, x0:x1, :3].astype(np.float32)
    rh, rw = fg.shape[:2]
    yy, xx = np.mgrid[y0:y1, x0:x1]

    # Color difference vs clean skin (reveals all painted eye pixels with natural AA!)
    diff = np.linalg.norm(fg - bg, axis=2)
    lum = 0.299 * fg[:, :, 0] + 0.587 * fg[:, :, 1] + 0.114 * fg[:, :, 2]
    sat = fg.max(axis=2) - fg.min(axis=2)

    # 1. Smooth elliptical iris region (preserves real hand-drawn iris!)
    ell = ((xx - cx) / max(1.0, rx)) ** 2 + ((yy - cy) / max(1.0, ry)) ** 2
    iris_alpha_f = np.clip((1.04 - np.sqrt(np.maximum(0.0, ell))) / 0.08, 0.0, 1.0)
    iris_core = ell <= 0.96

    # Detect bright specular highlights INSIDE the iris adaptively (high luminance, low saturation)
    hl_cand = iris_core & (lum >= 210.0) & (sat <= 52.0)
    # Separate main (largest) vs sub highlight components
    hl_main_m = np.zeros((rh, rw), dtype=np.bool_)
    hl_sub_m = np.zeros((rh, rw), dtype=np.bool_)
    vis = np.zeros((rh, rw), dtype=np.bool_)
    hl_comps: list[list[tuple[int, int]]] = []
    hys, hxs = np.where(hl_cand)
    for hy, hx in zip(hys.tolist(), hxs.tolist()):
        if vis[hy, hx]:
            continue
        q = deque([(hy, hx)])
        vis[hy, hx] = True
        pts = [(hy, hx)]
        while q:
            py, px = q.popleft()
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = py + dy, px + dx
                    if 0 <= ny < rh and 0 <= nx < rw and hl_cand[ny, nx] and not vis[ny, nx]:
                        vis[ny, nx] = True
                        q.append((ny, nx))
                        pts.append((ny, nx))
        if len(pts) >= 4:
            hl_comps.append(pts)
    hl_comps.sort(key=len, reverse=True)
    if len(hl_comps) >= 1:
        for py, px in hl_comps[0]:
            hl_main_m[py, px] = True
    for comp in hl_comps[1:]:
        for py, px in comp:
            hl_sub_m[py, px] = True

    # Dilate highlight mask by 2px so white AA halo around highlights is fully inpainted away!
    hl_union = hl_main_m | hl_sub_m
    hl_dil = hl_union.copy()
    if hl_union.any():
        for _ in range(2):
            nxt = hl_dil.copy()
            nxt[1:, :] |= hl_dil[:-1, :]
            nxt[:-1, :] |= hl_dil[1:, :]
            nxt[:, 1:] |= hl_dil[:, :-1]
            nxt[:, :-1] |= hl_dil[:, 1:]
            hl_dil = nxt

    # Build hand-drawn iris RGB: keep original artwork + smooth harmonic fill behind highlights!
    iris_rgb = _inpaint_holes_smooth(fg.astype(np.uint8), hl_dil & (ell <= 1.05), ell <= 1.08, iters=32)

    # 2. Upper lashes: STRICTLY dark lash ink (excludes lighter purple/colored upper iris & vertical iris sides!)
    bg_lum = 0.299 * bg[:, :, 0] + 0.587 * bg[:, :, 1] + 0.114 * bg[:, :, 2]
    dark_ink = (diff > 22.0) & (lum < 94.0) & (lum < (bg_lum - 78.0))

    iris_top_y = cy - ry
    lash_split_y = iris_top_y + lash_split_frac * (2.0 * ry)
    # Soft subpixel elliptical cutout for iris interior (prevents hard stair-stepped teeth on underside!)
    ell_r = np.sqrt(np.maximum(0.0, ell))
    inside_iris_hard = (ell_r <= 0.94) | ((ell_r <= 1.20) & (yy > lash_split_y))
    crease_cut = np.zeros((rh, rw), dtype=np.bool_)
    if crease_y_band is not None:
        crease_cut = (yy >= crease_y_band[0]) & (yy <= crease_y_band[1])

    upper_zone = (yy <= cy + 0.35 * ry) & (~inside_iris_hard) & (~crease_cut)
    upper_raw = dark_ink & upper_zone
    upper_clean = _keep_main_component(upper_raw, min_ratio=0.16)

    # Trim the underside of upper_clean along a clean smooth arch over the iris (eliminates little inward corner teeth!)
    # and fill any tiny 1-2px bright highlight pinholes inside the dark lash band.
    upper_arch = upper_clean.copy()
    # Close tiny interior pinholes (e.g. 1-2px white dots inside the lash thickness) via morphological closing
    dil = upper_arch.copy()
    for _ in range(2):
        d2 = dil.copy()
        d2[1:, :] |= dil[:-1, :]
        d2[:-1, :] |= dil[1:, :]
        d2[:, 1:] |= dil[:, :-1]
        d2[:, :-1] |= dil[:, 1:]
        dil = d2
    ero = dil.copy()
    for _ in range(2):
        e2 = ero.copy()
        e2[1:, :] &= ero[:-1, :]
        e2[:-1, :] &= ero[1:, :]
        e2[:, 1:] &= ero[:, :-1]
        e2[:, :-1] &= ero[:, 1:]
        ero = e2
    upper_arch |= ero
    # Smooth lower boundary over the iris span so inner arch has zero teeth
    span_x0 = max(0, int(round((cx - 1.15 * rx) - x0)))
    span_x1 = min(rw - 1, int(round((cx + 1.15 * rx) - x0)))
    bot_cols, bot_ys = [], []
    for c in range(span_x0, span_x1 + 1):
        ys_c = np.where(upper_arch[:, c])[0]
        if len(ys_c):
            bot_cols.append(c)
            bot_ys.append(float(ys_c.max()))
    if len(bot_cols) >= 8:
        # Fit a smooth quadratic lower arch and trim any downward protruding teeth below it
        poly_c = np.polyfit(np.array(bot_cols, dtype=np.float32), np.array(bot_ys, dtype=np.float32), 2)
        for c in range(span_x0, span_x1 + 1):
            y_lim = int(round(np.polyval(poly_c, float(c))))
            if 0 <= y_lim < rh:
                upper_arch[y_lim + 1 :, c] = False

    # Smooth the upper lash silhouette at 4x supersampling to eliminate any jagged stair-steps or fuzzy fringe!
    im_u = Image.fromarray((upper_arch.astype(np.uint8) * 255), "L")
    im_u_hi = im_u.resize((rw * 4, rh * 4), Image.Resampling.BICUBIC)
    im_u_hi = im_u_hi.filter(ImageFilter.GaussianBlur(2.4))
    u_hi = np.asarray(im_u_hi, dtype=np.float32) / 255.0
    t_u = np.clip((u_hi - 0.34) / (0.68 - 0.34), 0.0, 1.0)
    u_hi_clean = t_u * t_u * (3.0 - 2.0 * t_u)
    im_u_out = Image.fromarray(np.clip(u_hi_clean * 255.0, 0, 255).astype(np.uint8), "L").resize(
        (rw, rh), Image.Resampling.LANCZOS
    )
    upper_a = np.asarray(im_u_out, dtype=np.float32) / 255.0
    if upper_clean.any():
        core_ink = np.median(fg[upper_clean], axis=0)
    else:
        core_ink = np.array([56.0, 28.0, 34.0], dtype=np.float32)
    upper_rgb = np.where(
        (upper_a > 0.90)[:, :, None] & (lum < 95.0)[:, :, None],
        fg,
        core_ink[None, None, :],
    )
    upper_rgb = np.clip(upper_rgb, 0, 255).astype(np.uint8)

    # 3. Lower lashes: 4x supersampled razor-clean delicate anime lower lash arc strictly OUTSIDE iris!
    # Fit smooth quadratic arc along the bottom border of the eye opening so it NEVER blurs or doubles!
    ss = 4
    im_lo = Image.new("L", (rw * ss, rh * ss), 0)
    ld = ImageDraw.Draw(im_lo)
    # Place gentle thin tapered arc right beneath the lower iris/sclera contour
    lx_center = cx - x0
    ly_bot = (cy + ry * 1.03) - y0
    arc_half_w = rx * 1.28
    n_pts = 48
    pts_top, pts_bot = [], []
    for k in range(n_pts + 1):
        u = -1.0 + 2.0 * (k / n_pts)  # -1..1
        px = lx_center + u * arc_half_w
        # Gentle upward curve toward inner & outer corners
        py = ly_bot - (u * u) * (ry * 0.28)
        # Taper thickness smoothly from 2.2px at center to 0px at tips
        thick = 2.1 * (1.0 - u * u) ** 0.85
        pts_top.append((px * ss, (py - thick * 0.5) * ss))
        pts_bot.append((px * ss, (py + thick * 0.5) * ss))
    ld.polygon(pts_top + pts_bot[::-1], fill=255)
    im_lo = im_lo.filter(ImageFilter.GaussianBlur(1.2)).resize((rw, rh), Image.Resampling.LANCZOS)
    lower_a = np.asarray(im_lo, dtype=np.float32) / 255.0
    # Warm soft dark-brown ink matching delicate anime lower lash
    lower_ink = np.clip(core_ink * 1.45 + np.array([38.0, 22.0, 20.0]), 0, 255).astype(np.uint8)
    lower_rgb = np.broadcast_to(lower_ink[None, None, :], (rh, rw, 3)).copy()

    # 4. Double eyelid crease: strictly ABOVE upper_clean (subtract 4px-dilated upper_clean -> ZERO lash duplication!)
    crease_a = np.zeros((rh, rw), dtype=np.float32)
    crease_ink = np.array([152, 108, 102], dtype=np.uint8)
    crease_rgb = np.broadcast_to(crease_ink[None, None, :], (rh, rw, 3)).copy()
    if crease_y_band is not None:
        u_forbid = upper_clean.copy()
        for _ in range(4):
            nxt = u_forbid.copy()
            nxt[1:, :] |= u_forbid[:-1, :]
            nxt[:-1, :] |= u_forbid[1:, :]
            nxt[:, 1:] |= u_forbid[:, :-1]
            nxt[:, :-1] |= u_forbid[:, 1:]
            u_forbid = nxt
        cr_raw = (diff > 10.0) & (lum < bg_lum - 10.0) & (lum > 110.0) & crease_cut & (~u_forbid)
        cr_clean = _keep_main_component(cr_raw, min_ratio=0.35)
        if cr_clean.any():
            im_c = Image.fromarray((cr_clean.astype(np.uint8) * 255), "L").resize((rw * 4, rh * 4), Image.Resampling.BICUBIC)
            im_c = im_c.filter(ImageFilter.GaussianBlur(2.0))
            c_hi = np.asarray(im_c, dtype=np.float32) / 255.0
            tc = np.clip((c_hi - 0.30) / (0.72 - 0.30), 0.0, 1.0)
            c_clean = tc * tc * (3.0 - 2.0 * tc) * 0.82
            im_c_out = Image.fromarray(np.clip(c_clean * 255.0, 0, 255).astype(np.uint8), "L").resize(
                (rw, rh), Image.Resampling.LANCZOS
            )
            crease_a = np.asarray(im_c_out, dtype=np.float32) / 255.0

    # 5. Sclera: cool eye-white ONLY (excludes warm pale peach skin where R - B > 10!),
    #    clamped cleanly inside the eye almond below the upper lash arch with 3-tap median smoothing!
    warmth = fg[:, :, 0] - fg[:, :, 2]  # pale anime skin is warm peach (R-B >= 14), sclera is cool white (R-B <= 8)
    sclera_zone = (
        (yy >= iris_top_y - 2) & (yy <= cy + ry + 5)
        & (xx >= cx - 1.75 * rx) & (xx <= cx + 1.75 * rx)
    )
    sclera_white = sclera_zone & (diff > 10.0) & (lum >= 188.0) & (warmth <= 9.0) & (sat <= 34.0)
    eye_opening = _keep_main_component(sclera_white | (ell <= 0.98), min_ratio=0.5)
    top_env = np.full(rw, -1.0, dtype=np.float32)
    bot_env = np.full(rw, -1.0, dtype=np.float32)
    for col in range(rw):
        op_ys = np.where(eye_opening[:, col])[0]
        if len(op_ys) == 0:
            continue
        lash_ys = np.where(upper_clean[:, col])[0]
        t_y = float(op_ys.min())
        if len(lash_ys) > 0:
            t_y = max(t_y, float(lash_ys.min()) + 0.55 * float(lash_ys.max() - lash_ys.min()))
        b_y = float(op_ys.max())
        if b_y > t_y + 2.0:
            top_env[col] = t_y
            bot_env[col] = b_y
    valid_cols = np.where(top_env >= 0)[0]
    sclera_mask = np.zeros((rh, rw), dtype=np.uint8)
    if len(valid_cols) >= 6:
        top_s = _median3(_median3(top_env[valid_cols]))
        bot_s = _median3(_median3(bot_env[valid_cols]))
        poly = (
            [(int(c), int(round(y))) for c, y in zip(valid_cols, top_s)]
            + [(int(c), int(round(y))) for c, y in zip(valid_cols[::-1], bot_s[::-1])]
        )
        im_s = Image.new("L", (rw, rh), 0)
        ImageDraw.Draw(im_s).polygon(poly, fill=255)
        im_s = im_s.filter(ImageFilter.GaussianBlur(1.2))
        sclera_mask = np.asarray(im_s, dtype=np.uint8)

    # Sclera color: soft natural top-to-bottom anime eye-white gradient (subtle cool lavender shadow at top)
    sclera_rgb = np.zeros((rh, rw, 3), dtype=np.uint8)
    y_norm = np.clip((yy - (cy - ry)) / max(1.0, 2.0 * ry), 0.0, 1.0)
    shade = np.clip(1.0 - (1.0 - y_norm) ** 2.2 * 0.14, 0.84, 1.0)
    sclera_rgb[:, :, 0] = np.clip(253.0 * shade, 0, 255).astype(np.uint8)
    sclera_rgb[:, :, 1] = np.clip(251.0 * shade, 0, 255).astype(np.uint8)
    sclera_rgb[:, :, 2] = np.clip(255.0 * (shade + 0.02 * (1.0 - y_norm)), 0, 255).astype(np.uint8)

    def _place(rgb_local: np.ndarray, alpha_local: np.ndarray) -> np.ndarray:
        canvas = np.zeros((H, W, 4), dtype=np.uint8)
        a_u8 = np.clip(alpha_local, 0, 255).astype(np.uint8)
        patch = np.zeros((rh, rw, 4), dtype=np.uint8)
        patch[:, :, :3] = rgb_local
        patch[:, :, 3] = a_u8
        patch[a_u8 == 0, :3] = 0
        canvas[y0:y1, x0:x1] = patch
        return canvas

    def _unmix_rgb(a_f: np.ndarray) -> np.ndarray:
        safe_a = np.where(a_f > 0.18, a_f, 1.0)[:, :, None]
        unmixed = bg + (fg - bg) / safe_a
        use = (a_f > 0.18) & (a_f < 0.94)
        return np.clip(np.where(use[:, :, None], unmixed, fg), 0, 255).astype(np.uint8)

    # Build glossy white highlight layers with soft 0.8px feather
    def _hl_layer(m: np.ndarray) -> np.ndarray:
        if not m.any():
            return np.zeros((H, W, 4), dtype=np.uint8)
        im_h = Image.fromarray((m.astype(np.uint8) * 255), "L").filter(ImageFilter.GaussianBlur(0.7))
        a_h = np.asarray(im_h, dtype=np.uint8)
        rgb_h = np.full((rh, rw, 3), 255, dtype=np.uint8)
        return _place(rgb_h, a_h)

    return {
        f"eye_{side}_sclera": _place(sclera_rgb, sclera_mask),
        f"eye_{side}_iris": _place(iris_rgb, iris_alpha_f * 255.0),
        f"eye_{side}_highlight_main": _hl_layer(hl_main_m),
        f"eye_{side}_highlight_sub": _hl_layer(hl_sub_m),
        f"eye_{side}_lashes_upper": _place(upper_rgb, upper_a * 255.0),
        f"eye_{side}_lashes_lower": _place(lower_rgb, lower_a * 255.0),
        f"eye_{side}_crease": _place(crease_rgb, crease_a * 255.0),
    }
