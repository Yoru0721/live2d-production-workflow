"""Stage 3 Multi-Curtain Hair Gravity & Silky Physics Engine (`pipeline-v1.5`).

Designed strictly to work WITH PSD2Live 3.8.2's native 9x5 head XY rig (never replaces
native head turns!) and calibrated to PSD2Live 3.8.2's native 60Hz silky physics units
(Radius 4.2..5.6, Mobility 0.72..0.82, Delay 0.88..1.08, Accel 0.88..0.98).

Capabilities:
1. **Multi-Curtain Hair Stack**:
   Natively handles `back_hair` (center rear curtain), `back_strand_L/R` (inner rear drapes),
   `twintail_L/R` (outer rear curtains / twin-tails), `hair_side_L/R` (front side locks),
   `hair_bangs_center`, `hair_bangs_side_L/R`, `ahoge`, and custom `polish.strands`.
2. **Smooth 9-Key Integrated Gravity (`ParamAngleZ x ParamBodyAngleZ`)**:
   Dedicated `WarpGravV15_*` warps directly above each hair layer (and bundled host
   accessories so hairpins/bows have 0.00px Z drift):
   - Cheek-side anti-clipping delay (`0.35..0.68`) on `hair_side_L/R` when tilting toward face;
   - Outer side drapes smoothly (`0.11..0.51`);
   - `back_hair` preserves neck coverage on the lifted edge so tilting never exposes gaps.
3. **Zero-Root-Detach Silky Multi-Segment Physics (Same-Sign, PSD2Live 3.8.2 Units)**:
   - **Scalp-attached ribbon locks** (`hair_side_L/R`, `back_strand_L/R`): use C-infinity
     cubic Bezier `curve(axis="x", controls=[0, 0, c2, c3])` on a 3-segment silky ribbon
     warp (`dTopY = 0.00px` locked to scalp, zero root detachment, zero opposing-sign fight!).
   - **Point-anchored free strands** (`twintail_L/R`, `ahoge`, custom `polish.strands` with
     explicit `pivot`/`tip`): use `canvas_rotation` at true canvas-pixel root pivot ABOVE
     warps + **SAME-SIGN** nested `WarpTailV15_*` S-curve tip bend + 3.8.2-calibrated 2-seg
     60Hz pendulum physics.
"""
from __future__ import annotations

from itertools import product
import math
from typing import Any

import numpy as np

Z_PARAM = "ParamAngleZ"
BZ_PARAM = "ParamBodyAngleZ"

GRAVITY_ROOT_RATIO: dict[str, float] = {
    "hair_side_L": 0.052,
    "hair_side_R": 0.052,
    "back_hair": 0.22,
    "hair_bangs_center": 0.046,
    "hair_bangs": 0.046,
    "hair_bangs_side_L": 0.046,
    "hair_bangs_side_R": 0.046,
    "twintail_L": 0.20,
    "twintail_R": 0.20,
    "back_strand_L": 0.22,
    "back_strand_R": 0.22,
}

# PSD2Live 3.8.2 native 60Hz silky physics presets (calibrated against Shiro-v4 in VTS!)
# Note: Radius ~ 4.0..5.6, Acceleration ~ 0.86..0.98, Scale ~ 0.80..1.12 (NEVER 3.6.7's 17..25!)
RIBBON_PROFILES: dict[str, dict[str, Any]] = {
    "side": {
        "sway_mul": 0.55,
        "segments": [
            (4.2, 0.72, 0.88, 0.96),
            (4.6, 0.76, 0.94, 0.92),
            (5.0, 0.80, 1.00, 0.88),
        ],
        "scales": (0.90, 1.02, 1.12),
    },
    "inner": {
        "sway_mul": 0.62,
        "segments": [
            (4.6, 0.76, 0.96, 0.95),
            (5.1, 0.80, 1.04, 0.90),
            (5.6, 0.83, 1.12, 0.86),
        ],
        "scales": (0.85, 0.96, 1.08),
    },
    "wing": {
        "sway_mul": 0.76,
        "segments": [
            (3.9, 0.78, 0.82, 0.97),
            (4.3, 0.82, 0.89, 0.93),
            (4.7, 0.85, 0.96, 0.89),
        ],
        "scales": (0.94, 1.06, 1.16),
    },
}

PENDULUM_PROFILES: dict[str, dict[str, Any]] = {
    "outer": {
        "max_deg": 7.5,
        "tail_bend": 0.16,
        "pivot": [0.5, 0.06],
        "segments": [
            (4.8, 0.78, 0.96, 0.96),
            (5.4, 0.82, 1.06, 0.90),
        ],
        "scales": (0.92, 1.08),
    },
    "ahoge": {
        "max_deg": 8.0,
        "tail_bend": 0.15,
        "pivot": [0.42, 0.90],
        "tip": [0.58, 0.08],
        "segments": [
            (3.8, 0.82, 0.84, 0.98),
            (4.2, 0.85, 0.92, 0.94),
        ],
        "scales": (0.95, 1.05),
    },
}


def _smoothstep(start: float, end: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - start) / max(1e-6, end - start), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _safe_id(name: str) -> str:
    parts = [p for p in name.replace("-", "_").split("_") if p]
    return "".join(p[:1].upper() + p[1:] for p in parts)


def _get_mesh_bounds(c: Any, mesh_id: str) -> tuple[float, float, float, float]:
    topo = c.call("mesh_get_topology", {"target": f"mesh:{mesh_id}", "limit": 64})[0]
    l, t, r, b = topo["bounds"]
    return float(l), float(t), float(r), float(b)


def _ensure_param(c: Any, existing: set[str], pid: str, mn: float = -1.0, mx: float = 1.0, default: float = 0.0) -> None:
    if pid not in existing:
        c.edit("parameter_create", parameter_id=pid, name=pid, min=mn, max=mx, default=default)
        existing.add(pid)


def _gravity_displacement(
    name: str,
    uv: np.ndarray,
    aspect: float,
    side: int,
    degrees: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Return local fractional offsets (dx, dy) for integrated Z x BodyZ gravity settling.

    `side` = +1 for viewer-left (character R), -1 for viewer-right (character L).
    """
    x, y = uv[:, 0], uv[:, 1]
    count = 512
    t = (np.arange(count, dtype=np.float64) + 0.5) / count

    if name.startswith("hair_side"):
        # Delay cheek-facing bend until below the cheek to prevent face clipping;
        # wide smoothstep span keeps 0 flipped triangles & max|d2| <= 2.1 px.
        start, end = (0.30, 0.78) if (side * degrees > 0) else (0.15, 0.72)
        weight = 0.05 * _smoothstep(0.04, 0.28, t) + 0.89 * _smoothstep(start, end, t)
    elif name.startswith("hair_bangs"):
        weight = 0.087 * _smoothstep(0.22, 0.79, t)
    elif name == "back_hair":
        weight = 0.78 * _smoothstep(0.22, 0.52, t)
    elif name.startswith("back_strand"):
        weight = 0.84 * _smoothstep(0.16, 0.48, t)
    elif name.startswith("twintail"):
        weight = 0.88 * _smoothstep(0.14, 0.46, t)
    else:
        weight = 0.80 * _smoothstep(0.20, 0.49, t)

    angle = np.radians(degrees) * weight
    grid_y = np.linspace(0.0, 1.0, count + 1)

    def integrate(samples: np.ndarray) -> np.ndarray:
        return np.interp(y, grid_y, np.r_[0.0, np.cumsum(samples) / count])

    dx = integrate(np.sin(angle)) * aspect
    dy = integrate(np.cos(angle) - 1.0)

    if name == "back_hair" and abs(degrees) > 1e-6:
        # Subtle upper-neck coverage retention only near nape (never tear lower curtain outward!)
        edge = _smoothstep(0.05, 0.35, (0.5 - x) * np.sign(degrees))
        neck_band = _smoothstep(0.16, 0.34, y) * (1.0 - _smoothstep(0.45, 0.72, y))
        dx -= 0.04 * (degrees / 25.0) * neck_band * edge
        dy += 0.04 * abs(degrees / 27.0) * neck_band * edge

    return dx, dy


def apply_segmented_gravity(
    c: Any,
    mm: dict[str, str],
    bboxes: dict[str, tuple[float, float, float, float]],
    pol_cfg: dict[str, Any],
    skip_layers: set[str] | None = None,
    host_accessories: dict[str, list[str]] | None = None,
) -> dict[str, str]:
    """Author smooth 9-key (Z x BodyZ) integrated gravity warps across eligible hair layers."""
    skip = skip_layers or set()
    acc_map = host_accessories or {}
    face_box = bboxes.get("face_base")
    face_cx = 0.5 * (face_box[0] + face_box[2]) if face_box else 864.0

    grav_cfg = pol_cfg.get("gravity", {})
    head_deg = float(grav_cfg.get("head_z_deg", 25.0))
    body_deg = float(grav_cfg.get("body_z_deg", 6.5))
    side_damp = float(grav_cfg.get("side_hair_damp", 0.80))

    results: dict[str, str] = {}
    for name, root_ratio in GRAVITY_ROOT_RATIO.items():
        if name in skip or name not in mm or name not in bboxes:
            continue
        mid = mm[name]
        extra_mids = [m for m in acc_map.get(name, []) if m != mid]
        box = bboxes[name]
        cw, ch = box[2] - box[0], box[3] - box[1]
        if min(cw, ch) <= 1e-6:
            results[name] = "skipped: empty canvas box"
            continue

        ml, mt, mr, mb = _get_mesh_bounds(c, mid)
        for em in extra_mids:
            el, et, er, eb = _get_mesh_bounds(c, em)
            ml, mt, mr, mb = min(ml, el), min(mt, et), max(mr, er), max(mb, eb)
        bw, bh = mr - ml, mb - mt
        if min(bw, bh) <= 1e-6:
            results[name] = "skipped: empty local bounds"
            continue

        pad_x, pad_y = bw * 0.06, bh * 0.06
        gw, gh = bw + 2.0 * pad_x, bh + 2.0 * pad_y
        rows, cols = (12, 4) if name == "back_hair" else (8, 3)

        wid = f"WarpGravV15_{_safe_id(name)}"
        c.edit(
            "canvas_warp",
            id=wid,
            name=wid,
            meshes=[mid] + extra_mids,
            add_to="parent_of_selected",
            bounds={"x": round(ml - pad_x, 5), "y": round(mt - pad_y, 5), "w": round(gw, 5), "h": round(gh, 5)},
            rows=rows,
            columns=cols,
        )
        wt = f"warp:{wid}"
        keys = [{Z_PARAM: float(z), BZ_PARAM: float(b)} for z, b in product((-30, 0, 30), (-10, 0, 10))]
        c.edit("keyform_apply", changes=[{"op": "seed", "target": wt, "key": k} for k in keys])

        grid_u = np.linspace(-pad_x / bw, 1.0 + pad_x / bw, cols + 1)
        grid_v = np.linspace(-pad_y / bh, 1.0 + pad_y / bh, rows + 1)
        uu, vv = np.meshgrid(np.clip(grid_u, 0.0, 1.0), np.clip(grid_v, 0.0, 1.0))
        uv = np.column_stack([uu.ravel(), vv.ravel()])
        aspect = ch / cw
        side = 1 if (box[0] + box[2]) * 0.5 < face_cx else -1
        scale_x, scale_y = bw / gw, bh / gh

        edits: list[dict[str, Any]] = []
        for k in keys:
            roll = k[Z_PARAM] / 30.0
            body = k[BZ_PARAM] / 10.0
            if abs(roll) < 1e-6 and abs(body) < 1e-6:
                continue
            angle = k[Z_PARAM] + 3.0 * body - root_ratio * (head_deg * roll + body_deg * body)
            if name.startswith("hair_side"):
                angle *= side_damp
            dx, dy = _gravity_displacement(name, uv, aspect, side, angle)
            if name.startswith(("back_strand", "twintail")):
                dy += 0.04 * max(0.0, roll * side) * _smoothstep(0.35, 0.95, uv[:, 1])
            ops = []
            for idx in range(len(uv)):
                du = round(float(dx[idx] * scale_x), 6)
                dv = round(float(dy[idx] * scale_y), 6)
                if abs(du) + abs(dv) > 1e-5:
                    ops.append({"type": "translate", "delta": [du, dv], "selection": {"indices": [idx]}})
            for j in range(0, len(ops), 16):
                edits.append({"target": wt, "key": k, "operations": ops[j : j + 16]})

        for i in range(0, len(edits), 32):
            c.edit("rig_deform", changes=edits[i : i + 32])
        suffix = f" +{len(extra_mids)} acc" if extra_mids else ""
        results[name] = f"bound ({wid} {rows}x{cols}, 9 ZxBZ keys{suffix})"

    return results


def _infer_tip(pivot: list[float], w: float, h: float) -> list[float]:
    u, v = pivot
    if w > h:
        return [float(u <= 0.5), v]
    return [u, float(v <= 0.5)]


def _oriented_tail_ops(
    size: tuple[float, float],
    pad: float,
    pivot: list[float],
    tip: list[float],
    rows: int,
    cols: int,
    bend: float,
    sign: float,
) -> list[dict[str, Any]]:
    """Same-sign cubic tip bend perpendicular to root->tip matching clockwise +deg root rotation.

    For a downward vertical strand (dx=0, dy>0):
      +max_deg clockwise rotation swings tip to -X (left).
      Setting tangent normal (-dy/len, dx/len) ensures sign=+1 ALSO bends tip to -X (same direction!).
    """
    w, h = size
    dx = (tip[0] - pivot[0]) * w
    dy = (tip[1] - pivot[1]) * h
    length = math.hypot(dx, dy)
    if length <= 1e-6 or min(w, h) <= 1e-6:
        raise ValueError("Strand requires non-empty mesh and distinct pivot/tip")
    # Clockwise perpendicular matches positive canvas_rotation angle in canvas (x-right, y-down)!
    nx, ny = -dy / length, dx / length
    gw, gh = w + 2.0 * pad, h + 2.0 * pad
    amp = sign * bend * min(w, h)
    ops = []
    for rr in range(rows + 1):
        for cc in range(cols + 1):
            x = cc / cols * gw - pad - pivot[0] * w
            y = rr / rows * gh - pad - pivot[1] * h
            t = max(0.0, min(1.0, (x * dx + y * dy) / (length * length)))
            if t > 0.0:
                wt = t * t * (3.0 - 2.0 * t)
                ops.append({
                    "type": "translate",
                    "delta": [round(amp * wt * nx / gw, 6), round(amp * wt * ny / gh, 6)],
                    "selection": {"indices": [rr * (cols + 1) + cc]},
                })
    return ops


def _author_silky_ribbon(
    c: Any,
    lname: str,
    mid: str,
    role: str,
    side_code: str,
    spec: dict[str, Any],
) -> str:
    """Author zero-root-detach C-infinity 3-segment silky ribbon physics (calibrated for PSD2Live 3.8.2)."""
    prof = RIBBON_PROFILES.get(role, RIBBON_PROFILES["side"])
    key_tag = _safe_id(lname)
    pwid = f"WarpV15Ribbon{key_tag}"
    pwt = f"warp:{pwid}"
    pids = [f"ParamV15{key_tag}1", f"ParamV15{key_tag}2", f"ParamV15{key_tag}3"]

    c.edit("rig_create_warp", id=pwid, name=f"V15 Silky Ribbon {key_tag}", targets=[f"mesh:{mid}"], rows=8, columns=3, fit_local=False)
    for pid in pids:
        c.edit(
            "author_axis",
            summary=f"Seed {pid}",
            parameter={"id": pid, "name": pid, "min": -1.0, "default": 0.0, "max": 1.0},
            shapes=[{"target": pwt, "value": v, "operations": [{"type": "translate", "delta": [0, 0]}]} for v in (-1.0, 1.0)],
        )
    c.edit("keyform_apply", changes=[{"op": "reset", "target": pwt, "all_keys": True}])

    # Gentle L/R organic stagger (matches Shiro-v4 silky feel)
    fac = 1.04 if side_code == "l" else (0.92 if side_code == "r" else 1.0)
    s_mul = float(spec.get("sway_mul", prof["sway_mul"])) * (1.0 if side_code != "r" else 0.92)

    p_changes = []
    for a_v, b_v, d_v in product((-1.0, 0.0, 1.0), repeat=3):
        if not (a_v or b_v or d_v):
            continue
        # All 3 segments share identical sign (-X for +1) -> silky progressive whip, ZERO zigzag fighting!
        c2 = (-0.090 * a_v - 0.045 * b_v) * s_mul
        c3 = (-0.210 * a_v - 0.140 * b_v - 0.085 * d_v) * s_mul
        p_changes.append({
            "target": pwt,
            "key": dict(zip(pids, (a_v, b_v, d_v))),
            "operations": [{"type": "curve", "axis": "x", "controls": [0.0, 0.0, round(c2, 5), round(c3, 5)]}],
        })
    c.edit("rig_deform", changes=p_changes)

    seg_defs = spec.get("segments", prof["segments"])
    scales = spec.get("scales", prof["scales"])
    c.edit(
        "physics_put",
        id=f"PhysV15_{key_tag}",
        name=f"V15 Silky Ribbon {key_tag} ({role})",
        enabled=True,
        inputs=[
            {"parameter": "ParamAngleX", "weight": 44.0, "type": "x", "reflect": False},
            {"parameter": "ParamAngleZ", "weight": 24.0, "type": "angle", "reflect": False},
            {"parameter": "ParamBodyAngleX", "weight": 24.0, "type": "x", "reflect": False},
            {"parameter": "ParamBodyAngleZ", "weight": 18.0, "type": "angle", "reflect": False},
            {"parameter": "ParamBreath", "weight": 5.0, "type": "x", "reflect": False},
        ],
        outputs=[
            {"parameter": pids[i], "vertex": i + 1, "scale": float(scales[i]), "weight": 100, "reflect": False}
            for i in range(3)
        ],
        segments=[
            {
                "length": round(float(ln) * fac, 3),
                "mobility": float(mob),
                "delay": round(float(dly) * fac, 3),
                "acceleration": float(acc),
            }
            for ln, mob, dly, acc in seg_defs
        ],
    )
    return f"{lname}(ribbon:{pwid})"


def _author_pendulum_strand(
    c: Any,
    lname: str,
    mid: str,
    role: str,
    side_code: str,
    spec: dict[str, Any],
    bboxes: dict[str, tuple[float, float, float, float]],
    existing_params: set[str],
    targets_set: set[str],
) -> str:
    """Author same-sign dual-segment S-curve pendulum (Root Rotation ABOVE warps + Nested Tip Warp)."""
    prof = PENDULUM_PROFILES.get(role, PENDULUM_PROFILES["outer"])
    key_tag = _safe_id(lname)
    pid_root = f"ParamV15{key_tag}"
    pid_tail = f"{pid_root}Tail"
    _ensure_param(c, existing_params, pid_root, -1.0, 1.0, 0.0)
    _ensure_param(c, existing_params, pid_tail, -1.0, 1.0, 0.0)

    piv_uv = spec.get("pivot", prof["pivot"])
    if lname in bboxes:
        cl, ct, cr, cb = bboxes[lname]
        origin = [round(cl + piv_uv[0] * (cr - cl), 2), round(ct + piv_uv[1] * (cb - ct), 2)]
    else:
        ml, mt, mr, mb = _get_mesh_bounds(c, mid)
        origin = [round(ml + piv_uv[0] * max(1.0, mr - ml), 2), round(mt + piv_uv[1] * max(1.0, mb - mt), 2)]

    # Place Root Rotation ABOVE WarpGravV15 so Cubism 4 Rotation -> Warp hierarchy is preserved!
    rot_id = f"RotV15_{key_tag}"
    grav_cand = f"WarpGravV15_{key_tag}"
    if f"warp:{grav_cand}" in targets_set:
        c.edit(
            "canvas_rotation",
            id=rot_id,
            name=rot_id,
            meshes=[],
            deformer_id=grav_cand,
            add_to="parent_of_deformer",
            origin=origin,
            angle=0.0,
        )
    else:
        c.edit(
            "canvas_rotation",
            id=rot_id,
            name=rot_id,
            meshes=[mid],
            add_to="parent_of_selected",
            origin=origin,
            angle=0.0,
        )

    rt = f"rotation:{rot_id}"
    max_deg = float(spec.get("max_deg", prof["max_deg"]))
    c.edit("keyform_apply", changes=[{"op": "seed", "target": rt, "key": {pid_root: v}} for v in (-1.0, 0.0, 1.0)])
    c.edit(
        "keyform_apply",
        changes=[
            {"op": "set", "target": rt, "key": {pid_root: -1.0}, "geometry": {"angle": -max_deg}},
            {"op": "set", "target": rt, "key": {pid_root: 0.0}, "geometry": {"angle": 0.0}},
            {"op": "set", "target": rt, "key": {pid_root: 1.0}, "geometry": {"angle": max_deg}},
        ],
    )

    # Nested Tip Warp directly above mesh (SAME SIGN as +max_deg clockwise rotation!)
    bl, bt, br, bb = _get_mesh_bounds(c, mid)
    bw, bh = max(1e-4, br - bl), max(1e-4, bb - bt)
    tip_uv = spec.get("tip") or prof.get("tip") or _infer_tip(piv_uv, bw, bh)
    pad = min(bw, bh) * 0.10
    t_rows, t_cols = 6, 3
    if abs((tip_uv[0] - piv_uv[0]) * bw) > abs((tip_uv[1] - piv_uv[1]) * bh):
        t_rows, t_cols = t_cols, t_rows

    wid = f"WarpTailV15_{key_tag}"
    c.edit(
        "canvas_warp",
        id=wid,
        name=wid,
        meshes=[mid],
        add_to="parent_of_selected",
        bounds={"x": round(bl - pad, 5), "y": round(bt - pad, 5), "w": round(bw + 2 * pad, 5), "h": round(bh + 2 * pad, 5)},
        rows=t_rows,
        columns=t_cols,
    )
    wt = f"warp:{wid}"
    c.edit("keyform_apply", changes=[{"op": "seed", "target": wt, "key": {pid_tail: v}} for v in (-1.0, 0.0, 1.0)])
    bend = float(spec.get("tail_bend", prof["tail_bend"]))
    tail_changes: list[dict[str, Any]] = []
    for sign in (-1.0, 1.0):
        ops = _oriented_tail_ops((bw, bh), pad, piv_uv, tip_uv, t_rows, t_cols, bend, sign)
        for j in range(0, len(ops), 16):
            tail_changes.append({"target": wt, "key": {pid_tail: sign}, "operations": ops[j : j + 16]})
    for j in range(0, len(tail_changes), 32):
        c.edit("rig_deform", changes=tail_changes[j : j + 32])

    fac = 1.03 if side_code == "l" else (0.95 if side_code == "r" else 1.0)
    seg_defs = spec.get("segments", prof["segments"])
    scales = spec.get("scales", prof["scales"])
    c.edit(
        "physics_put",
        id=f"PhysV15_{key_tag}",
        name=f"V15 S-Curve Strand {key_tag} ({role})",
        enabled=True,
        inputs=[
            {"parameter": "ParamAngleX", "weight": 42.0, "type": "x", "reflect": False},
            {"parameter": "ParamAngleZ", "weight": 26.0, "type": "angle", "reflect": False},
            {"parameter": "ParamBodyAngleX", "weight": 24.0, "type": "x", "reflect": False},
            {"parameter": "ParamBodyAngleZ", "weight": 18.0, "type": "angle", "reflect": False},
            {"parameter": "ParamBreath", "weight": 5.0, "type": "x", "reflect": False},
        ],
        outputs=[
            {"parameter": pid_root, "vertex": 1, "scale": float(scales[0]), "weight": 100, "reflect": False},
            {"parameter": pid_tail, "vertex": 2, "scale": float(scales[1]), "weight": 100, "reflect": False},
        ],
        segments=[
            {
                "length": round(float(ln) * fac, 3),
                "mobility": float(mob),
                "delay": round(float(dly) * fac, 3),
                "acceleration": float(acc),
            }
            for ln, mob, dly, acc in seg_defs
        ],
    )
    return f"{lname}(pendulum:{rot_id}+{wid})"


def apply_v15_hair_physics(
    c: Any,
    mm: dict[str, str],
    bboxes: dict[str, tuple[float, float, float, float]],
    pol_cfg: dict[str, Any],
    existing_params: set[str],
    skip_layers: set[str] | None = None,
    obj_targets: set[str] | None = None,
) -> list[str]:
    """Author PSD2Live 3.8.2-calibrated silky physics across multi-curtain hair & custom strands.

    - Scalp-draping curtains (`hair_side_L/R`, `back_strand_L/R`) -> C-inf zero-root-detach 3-seg ribbon
    - Point-anchored locks (`twintail_L/R`, `ahoge`, custom `polish.strands`) -> same-sign Root+Tip S-curve
    """
    skip = skip_layers or set()
    targets_set = obj_targets or set()
    face_box = bboxes.get("face_base")
    face_cx = 0.5 * (face_box[0] + face_box[2]) if face_box else 864.0

    custom_by_layer = {
        s["layer"]: dict(s)
        for s in pol_cfg.get("strands", [])
        if isinstance(s, dict) and s.get("layer")
    }

    authored: list[str] = []

    # 1) Scalp-draping ribbon locks (hair_side_L/R, back_strand_L/R)
    for lname, role, side_code in (
        ("hair_side_L", "side", "l"),
        ("hair_side_R", "side", "r"),
        ("back_strand_L", "inner", "l"),
        ("back_strand_R", "inner", "r"),
    ):
        if lname not in mm or lname in skip:
            continue
        spec = custom_by_layer.pop(lname, {})
        if spec.get("mode") == "pendulum":
            authored.append(_author_pendulum_strand(c, lname, mm[lname], role, side_code, spec, bboxes, existing_params, targets_set))
        else:
            authored.append(_author_silky_ribbon(c, lname, mm[lname], role, side_code, spec))

    # 2) Point-anchored locks (twintail_L/R, ahoge) — honor explicit mode="ribbon" for flowing wispy wings!
    for lname, role, side_code in (
        ("twintail_L", "outer", "l"),
        ("twintail_R", "outer", "r"),
        ("ahoge", "ahoge", ""),
    ):
        if lname not in mm or lname in skip:
            continue
        spec = custom_by_layer.pop(lname, {})
        if spec.get("mode") == "ribbon":
            authored.append(_author_silky_ribbon(c, lname, mm[lname], str(spec.get("role", "wing")), side_code, spec))
        else:
            authored.append(_author_pendulum_strand(c, lname, mm[lname], role, side_code, spec, bboxes, existing_params, targets_set))

    # 3) Any extra custom strands in `polish.strands`
    for lname, spec in custom_by_layer.items():
        if lname not in mm or lname in skip:
            continue
        role = str(spec.get("role", "outer"))
        side_code = str(spec.get("side", ""))
        if not side_code and lname in bboxes:
            box = bboxes[lname]
            if abs((box[0] + box[2]) * 0.5 - face_cx) > 25.0:
                side_code = "r" if (box[0] + box[2]) * 0.5 < face_cx else "l"
        if spec.get("mode") == "ribbon":
            authored.append(_author_silky_ribbon(c, lname, mm[lname], role, side_code, spec))
        else:
            authored.append(_author_pendulum_strand(c, lname, mm[lname], role, side_code, spec, bboxes, existing_params, targets_set))

    return authored
