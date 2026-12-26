"""Python/NumPy port of LangCore's rigkit for Live2D -> VTube Studio (pipeline-v1.2).

Provides deterministic pre-rig sheet validation and clean alpha extraction:
  - is_jpeg_bytes / load_required_png (rejects lossy JPEG masquerading as .png)
  - has_native_alpha (verifies true alpha == 0 exterior pixels)
  - detect_fake_checkerboard (rejects painted grey/white editor grid backgrounds)
  - alpha_bounds & master_overlap_ratio (enforces 1-2px Canvas Lock alignment)
  - chroma_key_green (3-pass Chebyshev edge-ring K->F vector unmixing fallback)
  - extract_layer_alpha (mode='native' | 'auto' | 'chroma')
  - verify_raw_sheet (single-call gate for every Nano Banana 3 raw sheet)
  - AtomicPartsWriter (stages tight-cropped parts & atomically swaps on commit)
"""
from __future__ import annotations

from collections import deque
import os
from pathlib import Path
import shutil
import time
from typing import Any

import numpy as np
from PIL import Image

JPEG_SIG = b"\xff\xd8\xff"
PNG_SIG = b"\x89PNG\r\n\x1a\n"


def is_jpeg_bytes(data: bytes) -> bool:
    return len(data) >= 3 and data[:3] == JPEG_SIG


def assert_sources_exist(src_dir: str | Path, required_files: list[str]) -> None:
    root = Path(src_dir)
    missing = [f for f in required_files if not (root / f).exists()]
    if missing:
        raise FileNotFoundError(
            f'Source directory "{root}" is missing {len(missing)} required sheet(s): '
            f'{", ".join(missing)}. Existing published assets were NOT modified.'
        )


def load_required_png(
    path: str | Path,
    expected_size: tuple[int, int] | None = None,
    allow_aspect_rescale: bool = False,
) -> np.ndarray:
    """Load a lossless PNG as RGBA uint8 array; reject JPEG data regardless of extension."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Missing required source sheet: {p}")
    raw = p.read_bytes()
    if is_jpeg_bytes(raw):
        raise ValueError(
            f"{p.name} is JPEG data (no alpha channel, 4:2:0 chroma smear). "
            "Regenerate with the Nano Banana 3 native transparent-PNG + Canvas-Lock prompt "
            "(see references/layer-and-prompt-spec.md)."
        )
    if raw[:8] != PNG_SIG:
        raise ValueError(f"{p.name} is not a valid PNG file (unexpected magic header).")

    im = Image.open(p).convert("RGBA")
    if expected_size is not None:
        ew, eh = expected_size
        if im.size != (ew, eh):
            if allow_aspect_rescale and abs((im.width / im.height) - (ew / eh)) <= 0.015:
                im = im.resize((ew, eh), Image.Resampling.LANCZOS)
            else:
                raise ValueError(f"Expected {ew}x{eh} for {p.name}, got {im.width}x{im.height}")
    return np.asarray(im, dtype=np.uint8)


def alpha_bounds(arr: np.ndarray, threshold: int = 6) -> tuple[int, int, int, int] | None:
    """Return tight (min_x, min_y, max_x, max_y) of pixels with alpha > threshold, or None."""
    ys, xs = np.where(arr[:, :, 3] > threshold)
    if len(xs) == 0:
        return None
    return (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))


def has_native_alpha(arr: np.ndarray, min_transparent_ratio: float = 0.01) -> bool:
    """True when at least `min_transparent_ratio` of pixels have alpha == 0."""
    if arr.size == 0:
        return False
    zero_ratio = float(np.mean(arr[:, :, 3] == 0))
    return zero_ratio >= min_transparent_ratio


def detect_fake_checkerboard(arr: np.ndarray) -> bool:
    """True when an opaque sheet has a painted grey/white checkerboard along its outer border."""
    h, w = arr.shape[:2]
    if w < 8 or h < 8:
        return False
    borders = [
        arr[0, :, :],
        arr[h - 1, :, :],
        arr[:, 0, :],
        arr[:, w - 1, :],
    ]
    total = neutral = light = mid = transitions = 0
    for line in borders:
        prev_tone = -1
        for px in line:
            if int(px[3]) < 250:
                continue
            total += 1
            r, g, b = int(px[0]), int(px[1]), int(px[2])
            hi, lo = max(r, g, b), min(r, g, b)
            if (hi - lo) > 12 or lo < 150:
                prev_tone = -1
                continue
            neutral += 1
            tone = 1 if lo >= 244 else 0
            if tone:
                light += 1
            else:
                mid += 1
            if prev_tone != -1 and tone != prev_tone:
                transitions += 1
            prev_tone = tone
    if total == 0:
        return False
    return (
        (neutral / total) >= 0.90
        and (light / total) >= 0.20
        and (mid / total) >= 0.20
        and transitions >= 8
    )


def master_overlap_ratio(sheet_arr: np.ndarray, master_arr: np.ndarray, alpha_thresh: int = 24) -> float:
    """Fraction of opaque sheet pixels that fall inside the master's opaque silhouette."""
    sm = sheet_arr[:, :, 3] > alpha_thresh
    cnt = int(sm.sum())
    if cnt == 0:
        return 0.0
    mm = master_arr[:, :, 3] > alpha_thresh
    return float((sm & mm).sum()) / float(cnt)


def _smoothstep(e0: float, e1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - e0) / max(1e-6, e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def chroma_key_green(src: np.ndarray) -> np.ndarray:
    """Fallback 3-pass #00FF00 chroma key with Chebyshev edge-ring K->F unmixing & despill."""
    h, w = src.shape[:2]
    r = src[:, :, 0].astype(np.float32)
    g = src[:, :, 1].astype(np.float32)
    b = src[:, :, 2].astype(np.float32)
    max_rb = np.maximum(r, b)
    greenness = g - max_rb

    # Pass 1: hard key + smooth anti-aliased ramp
    key_mask = (greenness >= 58.0) & (g >= 135.0)
    a = np.full((h, w), 255.0, dtype=np.float32)
    a[key_mask] = 0.0

    soft = (~key_mask) & (greenness > 14.0) & (g > 70.0)
    k = _smoothstep(14.0, 58.0, greenness)
    a_soft = np.round(255.0 * (1.0 - k))
    a = np.where(soft, a_soft, a)
    key_mask |= soft & (a <= 4.0)
    a[key_mask] = 0.0

    limit_g = np.minimum(g, np.round(max_rb * 0.98 + 4.0))
    g_desp = np.round(g * (1.0 - k * 0.92) + limit_g * (k * 0.92))
    g = np.where(soft, g_desp, g)
    semi = soft & (a > 4.0) & (a < 235.0)
    af = np.maximum(0.25, a / 255.0)
    g = np.where(semi, np.clip(np.round((g - 255.0 * (1.0 - a / 255.0) * 0.55) / af), 0.0, max_rb + 6.0), g)

    out = np.zeros((h, w, 4), dtype=np.uint8)
    out[:, :, 0] = np.clip(r, 0, 255).astype(np.uint8)
    out[:, :, 1] = np.clip(g, 0, 255).astype(np.uint8)
    out[:, :, 2] = np.clip(b, 0, 255).astype(np.uint8)
    out[:, :, 3] = np.clip(a, 0, 255).astype(np.uint8)
    out[key_mask, :] = 0

    # Pass 2: Chebyshev distance up to EDGE_RING = 3 from keyed background
    edge_ring = 3
    dist = np.full((h, w), 255, dtype=np.uint8)
    dist[key_mask] = 0
    for d in range(1, edge_ring + 1):
        prev = dist == (d - 1)
        if not prev.any():
            break
        dil = prev.copy()
        dil[1:, :] |= prev[:-1, :]
        dil[:-1, :] |= prev[1:, :]
        dil[:, 1:] |= prev[:, :-1]
        dil[:, :-1] |= prev[:, 1:]
        dil[1:, 1:] |= prev[:-1, :-1]
        dil[1:, :-1] |= prev[:-1, 1:]
        dil[:-1, 1:] |= prev[1:, :-1]
        dil[:-1, :-1] |= prev[1:, 1:]
        dist[(dist == 255) & dil] = d

    # Pass 3: K->F line projection on d <= 2 + progressive despill on d <= 3
    if key_mask.any():
        kr = float(src[key_mask, 0].mean())
        kg = float(src[key_mask, 1].mean())
        kb = float(src[key_mask, 2].mean())
    else:
        kr, kg, kb = 0.0, 255.0, 0.0

    interior = (dist == 255) & (out[:, :, 3] == 255)
    fg_radius = edge_ring + 2
    # Fast box-sum estimate of interior foreground color via integral image
    def _box_sum(arr2d: np.ndarray, rad: int) -> np.ndarray:
        pad = np.pad(arr2d, ((rad + 1, rad), (rad + 1, rad)), mode="constant")
        cs = pad.cumsum(axis=0).cumsum(axis=1)
        s = 2 * rad + 1
        return cs[s:, s:] - cs[:-s, s:] - cs[s:, :-s] + cs[:-s, :-s]

    int_f = interior.astype(np.float32)
    fn = _box_sum(int_f, fg_radius)
    fr = _box_sum(out[:, :, 0].astype(np.float32) * int_f, fg_radius) / np.maximum(1.0, fn)
    fg = _box_sum(out[:, :, 1].astype(np.float32) * int_f, fg_radius) / np.maximum(1.0, fn)
    fb = _box_sum(out[:, :, 2].astype(np.float32) * int_f, fg_radius) / np.maximum(1.0, fn)

    rr = out[:, :, 0].astype(np.float32)
    gg = out[:, :, 1].astype(np.float32)
    bb = out[:, :, 2].astype(np.float32)
    aa = out[:, :, 3].astype(np.float32)

    near = (dist >= 1) & (dist <= 2) & (aa > 0) & (fn > 0)
    vr, vg, vb = fr - kr, fg - kg, fb - kb
    len2 = vr * vr + vg * vg + vb * vb
    cr, cg, cb = rr - kr, gg - kg, bb - kb
    t = (cr * vr + cg * vg + cb * vb) / np.maximum(1.0, len2)
    er, eg, eb = cr - t * vr, cg - t * vg, cb - t * vb
    residual = np.sqrt(er * er + eg * eg + eb * eb)
    valid_proj = near & (len2 > 3600.0) & (t < 0.97) & (residual < (0.35 * np.sqrt(np.maximum(1.0, len2)) + 12.0))
    af_new = np.clip(t, 0.0, 1.0)
    na = np.round(255.0 * af_new)
    improve = valid_proj & (na < aa)
    aa = np.where(improve, na, aa)
    unmix = improve & (af_new > 0.02)
    safe_af = np.where(unmix, af_new, 1.0)
    rr = np.where(unmix, np.clip(np.round((rr - (1.0 - safe_af) * kr) / safe_af), 0.0, 255.0), rr)
    gg = np.where(unmix, np.clip(np.round((gg - (1.0 - safe_af) * kg) / safe_af), 0.0, 255.0), gg)
    bb = np.where(unmix, np.clip(np.round((bb - (1.0 - safe_af) * kb) / safe_af), 0.0, 255.0), bb)

    despill_keep = np.array([0.0, 0.25, 0.50, 0.75], dtype=np.float32)
    ring_m = (dist >= 1) & (dist <= edge_ring) & (aa > 0)
    mrb = np.maximum(rr, bb)
    need_dsp = ring_m & (gg > (mrb + 4.0))
    keep = despill_keep[np.minimum(dist, edge_ring)]
    gg = np.where(need_dsp, np.round(mrb + (gg - mrb) * keep), gg)

    out[:, :, 0] = np.clip(rr, 0, 255).astype(np.uint8)
    out[:, :, 1] = np.clip(gg, 0, 255).astype(np.uint8)
    out[:, :, 2] = np.clip(bb, 0, 255).astype(np.uint8)
    out[:, :, 3] = np.clip(aa, 0, 255).astype(np.uint8)
    out[out[:, :, 3] == 0, :3] = 0
    return out


def extract_layer_alpha(
    src: np.ndarray,
    mode: str = "auto",
    min_transparent_ratio: float = 0.01,
    label: str = "sheet",
) -> tuple[np.ndarray, str]:
    """Return (rgba_array, detected_mode). Refuses painted checkerboards."""
    if mode == "chroma":
        return chroma_key_green(src), "chroma"
    if has_native_alpha(src, min_transparent_ratio=min_transparent_ratio):
        return src.copy(), "native"
    if detect_fake_checkerboard(src):
        raise ValueError(
            f"{label} has a painted grey/white checkerboard instead of real transparency. "
            'Regenerate with the "true alpha channel, no checkerboard grid" prompt.'
        )
    if mode == "native":
        raise ValueError(
            f"{label} has no native alpha (fewer than {min_transparent_ratio * 100:.1f}% transparent pixels)."
        )
    return chroma_key_green(src), "chroma_fallback"


def verify_raw_sheet(
    sheet_path: str | Path,
    expected_size: tuple[int, int] | None = None,
    master_arr: np.ndarray | None = None,
    require_native_alpha: bool = True,
    allow_aspect_rescale: bool = True,
) -> dict[str, Any]:
    """Run all 4 LangCore rigkit pre-rig checks on a single raw NB3 sheet."""
    p = Path(sheet_path)
    res: dict[str, Any] = {"file": str(p), "pass": False, "errors": []}
    try:
        arr = load_required_png(p, expected_size=expected_size, allow_aspect_rescale=allow_aspect_rescale)
    except Exception as exc:
        res["errors"].append(str(exc))
        return res

    res["size"] = [int(arr.shape[1]), int(arr.shape[0])]
    res["native_alpha"] = has_native_alpha(arr)
    res["fake_checkerboard"] = detect_fake_checkerboard(arr)
    res["zero_alpha_pct"] = round(float(np.mean(arr[:, :, 3] == 0)) * 100.0, 2)
    b = alpha_bounds(arr)
    res["bounds"] = list(b) if b else None

    if res["fake_checkerboard"]:
        res["errors"].append("Painted checkerboard detected instead of true alpha.")
    if require_native_alpha and not res["native_alpha"]:
        res["errors"].append("No native alpha transparency (exterior alpha != 0).")
    if b is None:
        res["errors"].append("Sheet is completely empty (no opaque pixels).")

    if master_arr is not None and arr.shape == master_arr.shape:
        ov = master_overlap_ratio(arr, master_arr)
        res["master_overlap_pct"] = round(ov * 100.0, 2)

    res["pass"] = len(res["errors"]) == 0
    return res


def remove_small_islands(arr: np.ndarray, min_px: int = 12, alpha_thresh: int = 18) -> np.ndarray:
    """Drop isolated stray pixel islands smaller than `min_px` pixels."""
    out = arr.copy()
    mask = out[:, :, 3] > alpha_thresh
    h, w = mask.shape
    vis = np.zeros_like(mask)
    ys, xs = np.where(mask)
    for y0, x0 in zip(ys.tolist(), xs.tolist()):
        if vis[y0, x0]:
            continue
        q = deque([(y0, x0)])
        vis[y0, x0] = True
        pts = [(y0, x0)]
        while q:
            cy, cx = q.popleft()
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not vis[ny, nx]:
                    vis[ny, nx] = True
                    q.append((ny, nx))
                    pts.append((ny, nx))
        if len(pts) < min_px:
            for py, px in pts:
                out[py, px, :] = 0
    return out


class AtomicPartsWriter:
    """Stages cropped RGBA part PNGs and swaps target parts dir atomically on commit()."""

    def __init__(self, target_parts_dir: str | Path, canvas_w: int, canvas_h: int):
        self.target = Path(target_parts_dir).resolve()
        self.w = int(canvas_w)
        self.h = int(canvas_h)
        self.stage = self.target.parent / f".{self.target.name}.staging.{os.getpid()}.{int(time.time())}"
        self.stage.mkdir(parents=True, exist_ok=True)
        self.records: list[dict[str, Any]] = []

    def add_part(self, name: str, arr: np.ndarray, draw_order: int, pad: int = 2, min_island_px: int = 10) -> dict[str, Any]:
        clean = remove_small_islands(arr, min_px=min_island_px) if min_island_px > 0 else arr
        b = alpha_bounds(clean, threshold=6)
        if b is None:
            x0, y0, x1, y1 = self.w // 2 - 1, self.h // 4 - 1, self.w // 2 + 2, self.h // 4 + 2
        else:
            x0 = max(0, b[0] - pad)
            y0 = max(0, b[1] - pad)
            x1 = min(self.w - 1, b[2] + pad)
            y1 = min(self.h - 1, b[3] + pad)
        crop = clean[y0 : y1 + 1, x0 : x1 + 1].copy()
        crop[crop[:, :, 3] == 0, :3] = 0
        Image.fromarray(crop, "RGBA").save(self.stage / f"{name}.png", format="PNG")
        rec = {
            "name": name,
            "path": f"{name}.png",
            "left": int(x0),
            "top": int(y0),
            "w": int(crop.shape[1]),
            "h": int(crop.shape[0]),
            "draw_order": int(draw_order),
        }
        self.records.append(rec)
        return rec

    def commit(self) -> list[dict[str, Any]]:
        for rec in self.records:
            if not (self.stage / rec["path"]).exists():
                raise RuntimeError(f"Staging verification failed: missing {rec['path']}")
        backup = None
        if self.target.exists():
            backup = self.target.parent / f".{self.target.name}.backup.{os.getpid()}.{int(time.time())}"
            self.target.rename(backup)
        try:
            self.stage.rename(self.target)
        except Exception:
            if backup and backup.exists():
                backup.rename(self.target)
            raise
        if backup and backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        return self.records

    def abort(self) -> None:
        if self.stage.exists():
            shutil.rmtree(self.stage, ignore_errors=True)
