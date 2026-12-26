"""Stage 3b: Commercial C-infinity single-arc cubic Bezier hair drape, turn, and silky ribbon physics.

Implements the validated v6.10 ripple-free formula:
- Replaces stepped `selection.rect` bands (which cause multi-segment washboard waves) with pure
  C-infinity analytical `type="curve", axis="x"` + uniform `dy` translate.
- Guarantees zero crown-root detachment (controls=[0, 0, c2, c3]), harmonious 3-segment damping,
  and staggered L/R organic motion.
"""
from __future__ import annotations

import itertools
from pathlib import Path
import shutil
from typing import Any

import numpy as np

from lib.config import read_json, write_json
from lib.p2l_bridge import setup_vts_kit

DEFAULT_XY_KEYS = [
    (-45.0, -30.0), (-45.0, 0.0), (-45.0, 30.0),
    (-30.0, -30.0), (-30.0, 0.0), (-30.0, 30.0),
    (0.0, -30.0), (0.0, 30.0),
    (30.0, -30.0), (30.0, 0.0), (30.0, 30.0),
    (45.0, -30.0), (45.0, 0.0), (45.0, 30.0),
]


def fit_cubic_bezier(vals: list[float], reg: float = 0.25) -> list[float]:
    """Least-squares fit of 4 C-inf cubic Bezier controls [c0, c1, c2, c3] to vertical band samples."""
    n = len(vals)
    t = (np.arange(n, dtype=np.float64) + 0.5) / n
    B = np.column_stack([(1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t ** 2, t ** 3])
    D2 = np.array([[1, -2, 1, 0], [0, 1, -2, 1]], dtype=np.float64) * reg
    A = np.vstack([B, D2])
    b = np.concatenate([np.asarray(vals, dtype=np.float64), [0.0, 0.0]])
    ctrl, *_ = np.linalg.lstsq(A, b, rcond=None)
    return [float(round(c, 5)) for c in ctrl]


def apply_hair_silk(c: Any, hair_cfg: dict[str, Any]) -> None:
    """Apply C-inf ripple-free side-hair warps & physics on an open PSD2Live session `c`."""
    calib_path = hair_cfg.get("turn_calib_json")
    calib = read_json(Path(calib_path)) if calib_path and Path(calib_path).exists() else None

    for side_cfg in hair_cfg.get("side_locks", []):
        side = side_cfg["side"]  # "L" or "R"
        bw = float(side_cfg["box_width"])
        bh = float(side_cfg["box_height"])

        # 1. C-inf X/Y head-turn tracking (if calibration profile supplied)
        turn_warp = side_cfg.get("turn_warp")
        if turn_warp and calib and side in calib.get("xy", {}):
            t_target = f"warp:{turn_warp}"
            c.edit("keyform_apply", changes=[{"op": "reset", "target": t_target, "all_keys": True}])
            changes = []
            for ax, ay in DEFAULT_XY_KEYS:
                kstr = f"{int(ax)},{int(ay)}"
                if kstr not in calib["xy"][side]:
                    continue
                bands = calib["xy"][side][kstr]
                xs_n = [b[0] / bw for b in bands]
                temple_idx = side_cfg.get("temple_band_indices", [2, 3, 4])
                dy_n = float(np.mean([bands[i][1] for i in temple_idx])) / bh
                changes.append({
                    "target": t_target,
                    "key": {"ParamAngleX": ax, "ParamAngleY": ay},
                    "operations": [
                        {"type": "curve", "axis": "x", "controls": fit_cubic_bezier(xs_n)},
                        {"type": "translate", "delta": [0.0, dy_n]},
                    ],
                })
            c.edit("rig_deform", changes=changes)
            print(f"HAIR_SILK: C-inf X/Y turn authored on {t_target} ({len(changes)} keys)", flush=True)

        # 2. C-inf single-arc Z gravity drape (zero washboard ripples!)
        drape_warp = side_cfg.get("drape_warp")
        if drape_warp:
            d_target = f"warp:{drape_warp}"
            c.edit("keyform_apply", changes=[{"op": "reset", "target": d_target, "all_keys": True}])
            tip_n = float(side_cfg.get("drape_tip_n", 1.15))
            mid_ratio = float(side_cfg.get("drape_mid_ratio", 0.24))
            d_changes = []
            for q in (-30.0, 30.0):
                sgn = q / 30.0
                lx, ly = (0.0, 0.0)
                if calib and side in calib.get("z", {}) and str(int(q)) in calib["z"][side]:
                    lx, ly = calib["z"][side][str(int(q))]["local"]
                D = sgn * tip_n
                ops = []
                if abs(lx) > 1e-4 or abs(ly) > 1e-4:
                    ops.append({"type": "translate", "delta": [lx / bw, ly / bh]})
                ops.append({"type": "curve", "axis": "x", "controls": [0.0, 0.0, mid_ratio * D, D]})
                d_changes.append({"target": d_target, "key": {"ParamAngleZ": q}, "operations": ops})
            c.edit("rig_deform", changes=d_changes)
            print(f"HAIR_SILK: C-inf Z gravity drape authored on {d_target}", flush=True)

        # 3. C-inf single-arc 3-segment silky ribbon physics
        phys_warp = side_cfg.get("phys_warp")
        phys_group = side_cfg.get("phys_group")
        pids = side_cfg.get("phys_params")
        if phys_warp and pids and len(pids) == 3:
            p_target = f"warp:{phys_warp}"
            c.edit("keyform_apply", changes=[{"op": "reset", "target": p_target, "all_keys": True}])
            s_mul = float(side_cfg.get("sway_scale", 1.0 if side == "L" else 0.94))
            p_changes = []
            for a, b, d in itertools.product((-1.0, 0.0, 1.0), repeat=3):
                if not (a or b or d):
                    continue
                c2 = (-0.090 * a - 0.045 * b) * s_mul
                c3 = (-0.210 * a - 0.140 * b - 0.085 * d) * s_mul
                p_changes.append({
                    "target": p_target,
                    "key": dict(zip(pids, (a, b, d))),
                    "operations": [{"type": "curve", "axis": "x", "controls": [0.0, 0.0, c2, c3]}],
                })
            c.edit("rig_deform", changes=p_changes)

            if phys_group:
                fac = float(side_cfg.get("pendulum_factor", 1.04 if side == "L" else 0.91))
                c.edit(
                    "physics_put",
                    id=phys_group,
                    name=f"Side Hair {side} (C-inf Silky Ribbon)",
                    enabled=True,
                    inputs=[
                        {"parameter": "ParamAngleX", "weight": 44, "type": "x", "reflect": False},
                        {"parameter": "ParamAngleZ", "weight": 24, "type": "angle", "reflect": False},
                        {"parameter": "ParamBodyAngleX", "weight": 24, "type": "x", "reflect": False},
                        {"parameter": "ParamBodyAngleZ", "weight": 18, "type": "angle", "reflect": False},
                        {"parameter": "ParamBreath", "weight": 5, "type": "x", "reflect": False},
                    ],
                    outputs=[
                        {"parameter": pids[0], "vertex": 1, "scale": 0.96, "weight": 100, "reflect": False},
                        {"parameter": pids[1], "vertex": 2, "scale": 1.08, "weight": 100, "reflect": False},
                        {"parameter": pids[2], "vertex": 3, "scale": 1.18, "weight": 100, "reflect": False},
                    ],
                    segments=[
                        {"length": 4.2 * fac, "mobility": 0.72, "delay": 0.88 * fac, "acceleration": 0.96},
                        {"length": 4.6 * fac, "mobility": 0.76, "delay": 0.94 * fac, "acceleration": 0.92},
                        {"length": 5.0 * fac, "mobility": 0.80, "delay": 1.00 * fac, "acceleration": 0.88},
                    ],
                )
            print(f"HAIR_SILK: C-inf ribbon physics authored on {p_target} ({phys_group})", flush=True)


def run(cfg: dict[str, Any], project_in: Path | None = None) -> Path:
    setup_vts_kit(cfg)
    from p2l_session import session  # type: ignore
    import kit_paths  # type: ignore
    import p2l_steps as steps  # type: ignore

    src_proj = (project_in or Path(cfg["paths"]["project_path"])).resolve()
    out_root = Path(cfg["paths"]["output_dir"]) / "hair_silk"
    work_dir = out_root / "work"
    export_dir = out_root / "export"
    for d in (work_dir, export_dir):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)

    proj_out = out_root / f"{cfg['character_id']}-hair-silk.psd2live"
    with session(work_dir, kit_paths.find_psd2live(), timeout=300) as c:
        c.call("project_open", {"state": c.state(), "path": str(src_proj), "discard_unsaved": True})
        apply_hair_silk(c, cfg.get("hair_silk", {}))
        c.call("project_save_as", {"state": c.state(), "path": str(proj_out)})
        write_json(out_root / "losses.json", steps.export_vts(c, export_dir))

    shutil.rmtree(work_dir, ignore_errors=True)
    print(f"HAIR_SILK PASS: saved {proj_out}", flush=True)
    return proj_out
