"""Stage 3d: Generalized Commercial Post-Rig Polish (`pipeline-v1.5`).

Preserves PSD2Live 3.8.2's clean native 9x5 XY head-turn rig while applying all battle-tested
VTS fixes plus `v1.5` multi-curtain hair gravity & calibrated 3.8.2 silky physics:
  1. Commercial semantic drawOrder normalization (multi-curtain back hair + accessories >= 475).
  2. Hide PSD2Live's desynced duplicate brow overlays (`brow_L/R（透过刘海）`).
  3. Lock lower-eyelid geometry during blink (`dMin = 0.00px`) AND fade `0.0 < Open < 0.55`.
  4. Optional `mouth_teeth` hiding (`polish.hide_teeth`).
  5. Bind host-attached accessories cleanly (3-pass union-grid barycentric sync for pins; rigid bind for bows).
  6. [v1.5] Hair Dynamics (`hair_mode`: `v1.5` multi-curtain 9-key `Z x BodyZ` integrated gravity
     with cheek-side anti-clipping delay + 3.8.2-calibrated zero-root-detach C-inf silky ribbons &
     same-sign point-anchored pendulums; OR `v1.4` classic C2/C-inf drapes).
  7. Smooth commercial physics tuning + VTS angle clamps + `EyeOpenLower=0.18` + `ScreenButton=-1`.
  8. 8px solid-border (`a >= 24`) atlas color bleed (`ring0 >= 95%`).
"""
from __future__ import annotations

import itertools
import json
import math
from pathlib import Path
import shutil
import subprocess
from typing import Any

import numpy as np
from PIL import Image

from lib.config import read_json
from lib.p2l_bridge import core_js_path, setup_vts_kit


def _layer_rect(cfg: dict[str, Any], name: str) -> tuple[float, float, float, float] | None:
    """Return (left, top, width, height) of a configured PSD layer from its PNG dimensions."""
    parts_dir = Path(cfg["paths"]["parts_dir"])
    for item in cfg.get("psd_layers", []):
        if item["name"] == name:
            p = Path(item["path"])
            if not p.is_absolute():
                p = (parts_dir / p).resolve()
            if p.exists():
                with Image.open(p) as im:
                    w, h = im.size
                return float(item.get("left", 0)), float(item.get("top", 0)), float(w), float(h)
    return None


def _bleed_atlas(tex_path: Path, radius: int = 8, solid_alpha: int = 24) -> None:
    """8-neighbor solid-border color bleed so mipmaps/VTS linear sampling never show dark halos."""
    im = Image.open(tex_path).convert("RGBA")
    arr = np.asarray(im, dtype=np.uint8).copy()
    h_t, w_t = arr.shape[:2]
    a = arr[..., 3]
    rgb = arr[..., :3].astype(np.float32)
    solid = a >= solid_alpha
    cur_rgb = np.where(solid[..., None], rgb, 0.0)
    cur_m = solid.copy()
    for _ in range(radius):
        acc_rgb = np.zeros_like(cur_rgb)
        acc_w = np.zeros(cur_m.shape, dtype=np.float32)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                ys_s = slice(max(0, -dy), h_t - max(0, dy))
                xs_s = slice(max(0, -dx), w_t - max(0, dx))
                ys_d = slice(max(0, dy), h_t - max(0, -dy))
                xs_d = slice(max(0, dx), w_t - max(0, -dx))
                w = cur_m[ys_s, xs_s].astype(np.float32)
                acc_rgb[ys_d, xs_d] += cur_rgb[ys_s, xs_s] * w[..., None]
                acc_w[ys_d, xs_d] += w
        ring = (~cur_m) & (acc_w > 0)
        cur_rgb[ring] = acc_rgb[ring] / acc_w[ring, None]
        cur_m |= ring
    out_arr = np.zeros_like(arr)
    out_arr[..., :3] = np.clip(np.round(np.where(solid[..., None], rgb, cur_rgb)), 0, 255).astype(np.uint8)
    out_arr[..., 3] = a
    Image.fromarray(out_arr, "RGBA").save(tex_path)


def _zero_axis_geometry(c: Any, target: str, axis_name: str, ref_val: float = 0.0) -> int:
    """Copy geometry from `axis_name == ref_val` to all other keys on `target`."""
    info = c.call("workspace_inspect", {"scope": "objects", "target": target})[0]
    axes = info.get("axes") or {}
    if axis_name not in axes:
        return 0
    vals_list = axes[axis_name]
    actual_ref = ref_val if ref_val in vals_list else min(vals_list, key=lambda v: abs(v - ref_val))
    copies = []
    for vals in itertools.product(*axes.values()):
        k = dict(zip(axes, vals))
        if k[axis_name] != actual_ref:
            copies.append({
                "op": "copy",
                "target": target,
                "from": dict(k, **{axis_name: actual_ref}),
                "key": k,
                "channels": ["geometry"],
            })
    for i in range(0, len(copies), 64):
        c.edit("keyform_apply", changes=copies[i:i + 64])
    return len(copies)


def _tune_commercial_physics(p3_path: Path) -> int:
    """Apply smooth Shiro-v4 / DeepSeek-chan commercial hair physics curves to physics3.json."""
    phys = json.loads(p3_path.read_text(encoding="utf-8"))
    tuned = 0
    for s in phys.get("PhysicsSettings", []):
        outs = s.get("Output", [])
        if not outs:
            continue
        out0 = outs[0]["Destination"]["Id"]
        verts = s.get("Vertices", [])

        # Strip blink inputs from bangs physics to prevent cheek-strand twitching
        if "Front" in out0 and "Hair" in out0:
            s["Input"] = [
                inp for inp in s.get("Input", [])
                if inp.get("Source", {}).get("Id") not in ("ParamEyeLOpen", "ParamEyeROpen")
            ]

        if ("HairBangs" in out0 or "Front" in out0) and "Crown" not in out0 and "Back" not in out0 and "Side" not in out0:
            if not out0.endswith("Y"):
                phase = 1.02 if "L1" in out0 else (0.98 if "R1" in out0 else 1.00)
                for vi, (rad, mob, dly, acc) in enumerate(
                    [(4.2 * phase, 0.86, 0.94 * phase, 1.08), (3.4 * phase, 0.82, 0.84 * phase, 0.98)],
                    start=1,
                ):
                    if vi < len(verts):
                        verts[vi]["Radius"] = round(rad, 3)
                        verts[vi]["Mobility"] = mob
                        verts[vi]["Delay"] = round(dly, 3)
                        verts[vi]["Acceleration"] = acc
                for o in outs:
                    o["Scale"] = 0.88
                tuned += 1
            else:
                if len(verts) > 1:
                    verts[1]["Radius"], verts[1]["Mobility"], verts[1]["Delay"], verts[1]["Acceleration"] = 4.6, 0.86, 0.92, 1.05
                for o in outs:
                    o["Scale"] = 0.82
                tuned += 1

        elif "CrownBack" in out0:
            for vi in range(1, len(verts)):
                verts[vi]["Radius"] = round(max(2.5, 4.0 - 0.5 * (vi - 1)), 3)
                verts[vi]["Mobility"] = round(max(0.45, 0.58 - 0.04 * (vi - 1)), 3)
                verts[vi]["Delay"] = round(max(0.55, 0.72 - 0.05 * (vi - 1)), 3)
                verts[vi]["Acceleration"] = 0.90
            for o in outs:
                o["Scale"] = round(o["Scale"] * 0.25, 4)
            tuned += 1

        elif "BackHair" in out0:
            if not out0.endswith("Y"):
                s["Input"] = [
                    {"Source": {"Target": "Parameter", "Id": "ParamAngleX"}, "Weight": 42.0, "Type": "X", "Reflect": False},
                    {"Source": {"Target": "Parameter", "Id": "ParamAngleZ"}, "Weight": 28.0, "Type": "Angle", "Reflect": False},
                    {"Source": {"Target": "Parameter", "Id": "ParamBodyAngleX"}, "Weight": 28.0, "Type": "X", "Reflect": False},
                    {"Source": {"Target": "Parameter", "Id": "ParamBodyAngleZ"}, "Weight": 22.0, "Type": "Angle", "Reflect": False},
                    {"Source": {"Target": "Parameter", "Id": "ParamBreath"}, "Weight": 6.0, "Type": "X", "Reflect": False},
                ]
                col_mul = 0.985 if "C1" in out0 else (1.000 if "L1" in out0 else 1.015)
                curve = [
                    (4.20 * col_mul, 0.76, 1.02 * col_mul, 0.98),
                    (4.80 * col_mul, 0.80, 1.10 * col_mul, 0.92),
                    (5.40 * col_mul, 0.83, 1.18 * col_mul, 0.88),
                ]
                scales = [0.55, 0.65, 0.72]
                for vi, (rad, mob, dly, acc) in enumerate(curve, start=1):
                    if vi < len(verts):
                        verts[vi]["Radius"] = round(rad, 3)
                        verts[vi]["Mobility"] = mob
                        verts[vi]["Delay"] = round(dly, 3)
                        verts[vi]["Acceleration"] = acc
                for oi, o in enumerate(outs):
                    o["Scale"] = scales[min(oi, len(scales) - 1)]
                tuned += 1
            else:
                s["Input"] = [
                    {"Source": {"Target": "Parameter", "Id": "ParamAngleY"}, "Weight": 50.0, "Type": "X", "Reflect": False},
                    {"Source": {"Target": "Parameter", "Id": "ParamBodyAngleY"}, "Weight": 26.0, "Type": "X", "Reflect": False},
                    {"Source": {"Target": "Parameter", "Id": "ParamBreath"}, "Weight": 8.0, "Type": "X", "Reflect": False},
                ]
                if len(verts) > 1:
                    verts[1]["Radius"], verts[1]["Mobility"], verts[1]["Delay"], verts[1]["Acceleration"] = 7.8, 0.82, 1.08, 0.98
                for o in outs:
                    o["Scale"] = 0.78
                tuned += 1

    p3_path.write_text(json.dumps(phys, ensure_ascii=False, indent=2), encoding="utf-8")
    return tuned


def _all_layer_bboxes(cfg: dict[str, Any]) -> dict[str, tuple[float, float, float, float]]:
    """Return {layer_name: (left, top, right, bottom)} in canvas pixels for all configured PSD layers."""
    parts_dir = Path(cfg["paths"]["parts_dir"]) if cfg["paths"].get("parts_dir") else None
    out: dict[str, tuple[float, float, float, float]] = {}
    for item in cfg.get("psd_layers", []):
        p = Path(item["path"])
        if not p.is_absolute() and parts_dir:
            p = (parts_dir / p).resolve()
        if p.exists():
            with Image.open(p) as im:
                w, h = im.size
            l = float(item.get("left", 0))
            t = float(item.get("top", 0))
            out[item["name"]] = (l, t, l + float(w), t + float(h))
    return out


def run(
    cfg: dict[str, Any],
    project_in: Path | None = None,
    hair_mode_override: str | None = None,
) -> Path:
    vts_kit_lib, _ = setup_vts_kit(cfg)
    from p2l_session import session  # type: ignore
    from p2l_review import paged  # type: ignore
    import kit_paths  # type: ignore
    import p2l_steps as steps  # type: ignore
    from lib.hair_v15 import apply_segmented_gravity, apply_v15_hair_physics

    out_root = Path(cfg["paths"]["output_dir"])
    src_proj = (project_in or Path(cfg["paths"]["project_path"])).resolve()
    base_dir = out_root / "base_rig"
    mm_path = base_dir / "mesh_map.json"
    if not mm_path.exists():
        alt_mm = src_proj.parent / "mesh_map.json"
        if alt_mm.exists():
            mm_path = alt_mm
        else:
            raise FileNotFoundError(
                f"mesh_map.json missing (run `rig-base` first): {mm_path} (also checked {alt_mm})"
            )
    mm: dict[str, str] = read_json(mm_path)

    out_proj = out_root / f"{cfg['character_id']}-polished.psd2live"
    work_dir = out_root / "polish_work"
    export_dir = Path(cfg["paths"]["model_dir"])
    shutil.rmtree(work_dir, ignore_errors=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(export_dir, ignore_errors=True)
    export_dir.mkdir(parents=True, exist_ok=True)

    pol_cfg = cfg.get("polish", {})
    hair_mode = str(hair_mode_override or pol_cfg.get("hair_mode", "v1.4")).strip().lower()
    hide_teeth = bool(pol_cfg.get("hide_teeth", True))
    hide_dup_brows = bool(pol_cfg.get("hide_through_bangs_brows", True))
    hide_crease = bool(pol_cfg.get("hide_eyelid_crease", False))
    fix_lower_lash = bool(pol_cfg.get("fix_lower_eyelid_blink", True))
    author_back_drape = bool(pol_cfg.get("back_hair_c2_drape", True))
    author_front_silk = bool(pol_cfg.get("front_side_c_inf_silk", True))
    hide_crown_back = bool(pol_cfg.get("hide_crown_back_when_draped", author_back_drape))
    bboxes = _all_layer_bboxes(cfg)

    print(f"POLISH CONFIG: head=native(psd2live-3.8.2), hair_mode={hair_mode}", flush=True)

    with session(work_dir, kit_paths.find_psd2live(), timeout=300) as c:
        c.call("project_open", {"state": c.state(), "path": str(src_proj), "discard_unsaved": True})
        objs = paged(c, "objects")
        parents = {o["target"]: o.get("parentId") for o in objs}
        obj_targets = set(parents.keys())
        existing_params = {p["id"] for p in paged(c, "parameters")}

        # 1. Commercial semantic drawOrder & overlay opacity fixes
        default_orders = {
            "back_hair": 10,
            "back_strand_R": 12,
            "back_strand_L": 13,
            "legs_lower": 15,
            "twintail_R": 16,
            "twintail_L": 18,
            "collar_back": 35,
            "hair_crown_back": 38,
            "body_inner": 40,
            "skirt": 42,
            "arm_R": 52,
            "arm_L": 54,
            "jacket_torso": 60,
            "ear_L": 84,
            "ear_R": 85,
            "face_base": 90,
            "hair_shadow_face": 375,
            "brow_R": 390,
            "brow_L": 400,
            "hair_bangs_center": 412,
            "hair_bangs": 412,
            "hair_bangs_side_R": 425,
            "hair_bangs_side_L": 428,
            "hair_side_R": 435,
            "hair_side_L": 438,
            "ahoge": 442,
            "hair_bangs_center（透过刘海）": 462,
            "hair_bangs（透过刘海）": 462,
            "eye_R_lashes_upper（透过刘海）": 467,
            "eye_L_lashes_upper（透过刘海）": 468,
        }
        # Merge user overrides (ensure accessories always sit >= 520 above PSD2Live's highest auto-bumped front hair 480!)
        merged_orders = dict(default_orders)
        merged_orders.update(cfg.get("draw_order_overrides", {}))
        for lname in mm:
            if any(k in lname.lower() for k in ("hairpin", "clip", "bow_head")):
                merged_orders[lname] = max(int(merged_orders.get(lname, 520)), 520 if "pin" in lname.lower() or "clip" in lname.lower() else 525)

        struct_edits = []
        for lname, od in merged_orders.items():
            mid = mm.get(lname)
            if mid and f"mesh:{mid}" in parents:
                struct_edits.append({"action": "static", "kind": "mesh", "id": mid, "draw_order": int(od)})

        # 2. Hide desynced PSD2Live duplicate brows (`brow_L/R（透过刘海）`) & bangs translucent ghost (`*_2`)!
        if hide_dup_brows:
            for lname in ("brow_L（透过刘海）", "brow_R（透过刘海）", "hair_bangs_center（透过刘海）", "hair_bangs（透过刘海）"):
                mid = mm.get(lname)
                if mid and f"mesh:{mid}" in parents:
                    struct_edits.append({"action": "static", "kind": "mesh", "id": mid, "opacity": 0.0})
        if hide_crease:
            for lname in ("eye_L_crease", "eye_R_crease"):
                mid = mm.get(lname)
                if mid and f"mesh:{mid}" in parents:
                    struct_edits.append({"action": "static", "kind": "mesh", "id": mid, "opacity": 0.0})
        if hide_crown_back and "hair_crown_back" in mm:
            mid = mm["hair_crown_back"]
            if f"mesh:{mid}" in parents:
                struct_edits.append({"action": "static", "kind": "mesh", "id": mid, "opacity": 0.0})
        for lname in ("eye_L_lashes_upper（透过刘海）", "eye_R_lashes_upper（透过刘海）"):
            mid = mm.get(lname)
            if mid and f"mesh:{mid}" in parents:
                struct_edits.append({"action": "static", "kind": "mesh", "id": mid, "opacity": 0.25})
        if struct_edits:
            c.edit("rig_edit_structure", edits=struct_edits)
            print(f"POLISH: applied {len(struct_edits)} semantic drawOrder/opacity fixes", flush=True)

        # 3. Optional mouth_teeth hiding (clean anime mouth)
        if hide_teeth and "mouth_teeth" in mm:
            tm = mm["mouth_teeth"]
            if f"mesh:{tm}" in parents:
                c.edit("rig_edit_structure", edits=[{"action": "static", "kind": "mesh", "id": tm, "opacity": 0.0}])
                t_info = c.call("workspace_inspect", {"scope": "objects", "target": f"mesh:{tm}"})[0]
                t_axes = t_info.get("axes") or {}
                if "ParamMouthOpenY" in t_axes:
                    copies = []
                    for vals in itertools.product(*t_axes.values()):
                        k = dict(zip(t_axes, vals))
                        if k["ParamMouthOpenY"] != 0.0:
                            copies.append({
                                "op": "copy", "target": f"mesh:{tm}",
                                "from": dict(k, ParamMouthOpenY=0.0), "key": k, "channels": ["opacity"],
                            })
                    for i in range(0, len(copies), 64):
                        c.edit("keyform_apply", changes=copies[i:i + 64])
                print(f"POLISH: hid mouth_teeth ({tm}) across all mouth-open keys", flush=True)

        # 4. Lower-eyelid blink fix (two-step copy: lock geometry at open rest, then restore opacity=0.0 for Open<0.55!)
        if fix_lower_lash:
            for lname, open_p in [("eye_L_lashes_lower", "ParamEyeLOpen"), ("eye_R_lashes_lower", "ParamEyeROpen")]:
                mid = mm.get(lname)
                if not mid or f"mesh:{mid}" not in parents:
                    continue
                mt = f"mesh:{mid}"
                n_geo = _zero_axis_geometry(c, mt, open_p, ref_val=1.0)
                info = c.call("workspace_inspect", {"scope": "objects", "target": mt})[0]
                vals = sorted((info.get("axes") or {}).get(open_p, []))
                op_copies = [
                    {"op": "copy", "target": mt, "from": {open_p: 0.0}, "key": {open_p: v}, "channels": ["opacity"]}
                    for v in vals if 0.0 < v < 0.55
                ]
                if op_copies:
                    c.edit("keyform_apply", changes=op_copies)
                print(f"POLISH: fixed lower eyelid {lname} ({mid}): locked {n_geo} geo keys, faded {len(op_copies)} blink keys", flush=True)

        # 5. Bind configured accessories (rigid-bind outer bows; 3-pass barycentric sync interior hairpins)
        host_l_name = "hair_bangs_side_L" if "hair_bangs_side_L" in mm else ("hair_side_L" if "hair_side_L" in mm else "hair_bangs")
        host_r_name = "hair_bangs_side_R" if "hair_bangs_side_R" in mm else ("hair_side_R" if "hair_side_R" in mm else "hair_bangs")
        bound_with_bangs_l: list[str] = []
        bound_with_bangs_r: list[str] = []
        for acc_spec in pol_cfg.get("accessory_binds", []):
            acc_mid = mm.get(acc_spec["layer"])
            host_mid = mm.get(acc_spec["host_layer"])
            if not acc_mid or not host_mid or f"mesh:{acc_mid}" not in parents:
                continue
            hp = parents[f"mesh:{host_mid}"]
            c.edit("object_edit_appearance", edits=[{"action": "bind", "kind": "mesh", "id": acc_mid, "parent_id": hp, "space": "canvas"}])
            c.edit("keyform_apply", changes=[{"op": "reset", "target": f"mesh:{acc_mid}", "all_keys": True}])
            if acc_spec["host_layer"] == host_l_name:
                bound_with_bangs_l.append(f"mesh:{acc_mid}")
            elif acc_spec["host_layer"] == host_r_name:
                bound_with_bangs_r.append(f"mesh:{acc_mid}")
            if acc_spec.get("barycentric_sync", False):
                # Use UNION of host axes and accessory's existing axes (prevents zombie zero keys at +/-30!)
                h_ax = c.call("workspace_inspect", {"scope": "objects", "target": f"mesh:{host_mid}"})[0].get("axes") or {}
                a_ax = c.call("workspace_inspect", {"scope": "objects", "target": f"mesh:{acc_mid}"})[0].get("axes") or {}
                ux = sorted(set(h_ax.get("ParamAngleX", [-45, -30, 0, 30, 45])) | set(a_ax.get("ParamAngleX", [])))
                uy = sorted(set(h_ax.get("ParamAngleY", [-30, -15, 0, 15, 30])) | set(a_ax.get("ParamAngleY", [])))
                sync_script = Path(__file__).resolve().parent.parent / "lib" / "attach_sync_keys.mjs"
                att = {"name": acc_spec["layer"], "accessory_mesh": acc_mid, "host_mesh": host_mid, "x_keys": ux, "y_keys": uy}
                for it in (1, 2, 3):
                    bdir = work_dir / f"sync_{acc_mid}_it{it}"
                    shutil.rmtree(bdir, ignore_errors=True)
                    bdir.mkdir(exist_ok=True)
                    steps.export_vts(c, bdir)
                    kpath = work_dir / f"sync_{acc_mid}_it{it}.json"
                    subprocess.check_call(["node", str(sync_script), str(vts_kit_lib / "core_load.mjs"), str(core_js_path(cfg)), str(bdir), str(kpath), json.dumps(att)])
                    edits = json.loads(kpath.read_text(encoding="utf-8"))
                    if it == 1:
                        ukeys = sorted({tuple(sorted(e["key"].items())) for e in edits})
                        c.edit("keyform_apply", changes=[{"op": "seed", "key": dict(k), "target": f"mesh:{acc_mid}"} for k in ukeys])
                    for i in range(0, len(edits), 96):
                        c.edit("rig_deform", changes=edits[i:i + 96])
            print(f"POLISH: bound accessory {acc_spec['layer']} -> {acc_spec['host_layer']} ({hp})", flush=True)

        # 6 & 7. Hair Gravity & Dynamics (`v1.5` per-vertex gravity + dual-seg S-curve whip OR `v1.4` C2/C-inf warps)
        used_v15_back_gravity = False
        used_v15_front_strands = False
        if hair_mode == "v1.5":
            if "warp:WarpDeformHairBackFollow" in parents:
                n_zb = _zero_axis_geometry(c, "warp:WarpDeformHairBackFollow", "ParamAngleZ", ref_val=0.0)
                print(f"POLISH [v1.5 hair]: zeroed {n_zb} BackFollow Z keys", flush=True)
            if "warp:WarpDeformHairFrontFollow" in parents:
                n_zf = _zero_axis_geometry(c, "warp:WarpDeformHairFrontFollow", "ParamAngleZ", ref_val=0.0)
                print(f"POLISH [v1.5 hair]: zeroed {n_zf} FrontFollow Z keys", flush=True)

            # 6a. Per-vertex/lattice integrated Z x BodyZ gravity settling (shared with host accessories -> 0px Z drift!)
            host_acc_mids: dict[str, list[str]] = {}
            for acc_spec in pol_cfg.get("accessory_binds", []):
                amid = mm.get(acc_spec["layer"])
                hname = acc_spec.get("host_layer")
                if amid and hname and f"mesh:{amid}" in parents:
                    host_acc_mids.setdefault(hname, []).append(amid)
            grav_res = apply_segmented_gravity(c, mm, bboxes, pol_cfg, host_accessories=host_acc_mids)
            print(f"POLISH [v1.5 gravity]: {grav_res}", flush=True)
            used_v15_back_gravity = grav_res.get("back_hair", "").startswith("bound")

            # Refresh object set so point-anchored pendulums place RotV15 ABOVE WarpGravV15
            objs = paged(c, "objects")
            obj_targets = {o["target"] for o in objs}

            # 6b. 3.8.2-calibrated silky ribbons (scalp-locked) + same-sign pendulums (twintails/ahoge/custom)
            strand_res = apply_v15_hair_physics(c, mm, bboxes, pol_cfg, existing_params, obj_targets=obj_targets)
            print(f"POLISH [v1.5 hair physics]: {strand_res}", flush=True)
            used_v15_front_strands = any(s.startswith(("hair_side_L", "hair_side_R")) for s in strand_res)

        # 6 (v1.4 / fallback). Back-hair 24-row C2 Upper-Neck Gravity Drape
        if author_back_drape and not used_v15_back_gravity and "back_hair" in mm and "warp:WarpDeformHairBackFollow" in parents:
            n_zb = _zero_axis_geometry(c, "warp:WarpDeformHairBackFollow", "ParamAngleZ", ref_val=0.0)
            bh_rect = _layer_rect(cfg, "back_hair")
            face_rect = _layer_rect(cfg, "face_base")
            if bh_rect:
                _, by0, bw, bh = bh_rect
                # Estimate upper-neck pivot right near chin bottom (face_top + 0.92 * face_h)
                chin_y = (face_rect[1] + face_rect[3] * 0.92) if face_rect else (by0 + bh * 0.35)
                mid_y = float(pol_cfg.get("back_drape_mid_y", chin_y))
                span_w = float(pol_cfg.get("back_drape_width", max(640.0, bh * 0.42)))
                amp = float(pol_cfg.get("back_drape_amp", 0.375 if bh >= 1700 else 0.48))
                twist = float(pol_cfg.get("back_drape_twist", 0.14))

                drape_id = "WarpPolishBackDrape"
                dt = f"warp:{drape_id}"
                c.edit("rig_create_warp", id=drape_id, name="Upper-Neck Gravity Drape",
                       targets=[f"mesh:{mm['back_hair']}"], rows=24, columns=6, fit_local=False)
                c.edit("author_axis", summary="Upper-neck gravity drape Z", parameter={"id": "ParamAngleZ"},
                       shapes=[{"target": dt, "value": q, "operations": [{"type": "translate", "delta": [0, 0]}]} for q in (-30.0, 30.0)])
                n_rows, n_cols = 25, 19
                d_changes = []
                for q in (-30.0, 30.0):
                    ops = []
                    for i in range(n_rows):
                        y = by0 + bh * i / (n_rows - 1)
                        u = max(0.0, min(1.0, (y - mid_y) / span_w + 0.5))
                        w = u * u * (3.0 - 2.0 * u)
                        if w == 0.0:
                            continue
                        length = span_w * (u ** 3 - 0.5 * u ** 4) + max(0.0, y - mid_y - span_w * 0.5)
                        gain = 1.0 - 0.14 * max(0.0, min(1.0, (i - 14.0) / 10.0))
                        for j in range(n_cols):
                            x = bw * (j / (n_cols - 1) - 0.5)
                            angle = -(q / 30.0) * twist * w
                            dx = ((q / 30.0) * amp * length + x * (math.cos(angle) - 1.0)) * gain
                            dy = (-0.095 * length + x * math.sin(angle)) * gain
                            ops.append({"type": "translate", "delta": [dx / bw, dy / bh], "selection": {"indices": [n_cols * i + j]}})
                    for k in range(0, len(ops), 16):
                        d_changes.append({"target": dt, "key": {"ParamAngleZ": q}, "operations": ops[k:k + 16]})
                for k in range(0, len(d_changes), 32):
                    c.edit("rig_deform", changes=d_changes[k:k + 32])
                print(f"POLISH: zeroed {n_zb} BackFollow Z keys + authored C2 upper-neck drape (mid_y={mid_y:.0f}, amp={amp})", flush=True)

        # 7 (v1.4 / fallback). Front side-hair C-inf Z gravity drape + 3-segment silky ribbon physics
        if author_front_silk and not used_v15_front_strands and "warp:WarpDeformHairFrontFollow" in parents:
            n_zf = _zero_axis_geometry(c, "warp:WarpDeformHairFrontFollow", "ParamAngleZ", ref_val=0.0)
            side_tip_l = float(pol_cfg.get("side_drape_tip_l", 0.58))
            side_tip_r = float(pol_cfg.get("side_drape_tip_r", 0.55))

            drape_jobs: list[tuple[str, str, list[str], float, float]] = []
            if "hair_side_L" in mm:
                drape_jobs.append(("WarpPolishSideDrapeL", "Side Lock L Gravity Drape", [f"mesh:{mm['hair_side_L']}"], side_tip_l, 0.25))
            if "hair_side_R" in mm:
                drape_jobs.append(("WarpPolishSideDrapeR", "Side Lock R Gravity Drape", [f"mesh:{mm['hair_side_R']}"], side_tip_r, 0.25))
            if "hair_bangs_side_L" in mm:
                drape_jobs.append(("WarpPolishBangsSideDrapeL", "Bangs Side L Drape", [f"mesh:{mm['hair_bangs_side_L']}"] + bound_with_bangs_l, 0.14, 0.22))
            if "hair_bangs_side_R" in mm:
                drape_jobs.append(("WarpPolishBangsSideDrapeR", "Bangs Side R Drape", [f"mesh:{mm['hair_bangs_side_R']}"] + bound_with_bangs_r, 0.14, 0.22))

            for wid, wname, targets, tip_n, mid_r in drape_jobs:
                c.edit("rig_create_warp", id=wid, name=wname, targets=targets, rows=8, columns=3, fit_local=False)
                wt = f"warp:{wid}"
                c.edit("author_axis", summary=wname, parameter={"id": "ParamAngleZ"},
                       shapes=[{"target": wt, "value": q, "operations": [{"type": "translate", "delta": [0, 0]}]} for q in (-30.0, 30.0)])
                changes = []
                for q in (-30.0, 30.0):
                    D = (q / 30.0) * tip_n
                    changes.append({"target": wt, "key": {"ParamAngleZ": q}, "operations": [{"type": "curve", "axis": "x", "controls": [0.0, 0.0, round(mid_r * D, 5), round(D, 5)]}]})
                c.edit("rig_deform", changes=changes)

            # 3-segment silky ribbon physics on hair_side_L & hair_side_R
            for side, lname, s_mul, fac in [("L", "hair_side_L", 0.55, 1.04), ("R", "hair_side_R", 0.50, 0.91)]:
                if lname not in mm:
                    continue
                pwid = f"WarpPolishSidePhys{side}"
                pwt = f"warp:{pwid}"
                pids = [f"ParamSide{side}1", f"ParamSide{side}2", f"ParamSide{side}3"]
                c.edit("rig_create_warp", id=pwid, name=f"Side Lock {side} Silky Physics", targets=[f"mesh:{mm[lname]}"], rows=8, columns=3, fit_local=False)
                for pid in pids:
                    c.edit("author_axis", summary=f"Seed {pid}",
                           parameter={"id": pid, "name": pid, "min": -1.0, "default": 0.0, "max": 1.0},
                           shapes=[{"target": pwt, "value": v, "operations": [{"type": "translate", "delta": [0, 0]}]} for v in (-1.0, 1.0)])
                c.edit("keyform_apply", changes=[{"op": "reset", "target": pwt, "all_keys": True}])
                p_changes = []
                for a_v, b_v, d_v in itertools.product((-1.0, 0.0, 1.0), repeat=3):
                    if not (a_v or b_v or d_v):
                        continue
                    c2 = (-0.090 * a_v - 0.045 * b_v) * s_mul
                    c3 = (-0.210 * a_v - 0.140 * b_v - 0.085 * d_v) * s_mul
                    p_changes.append({"target": pwt, "key": dict(zip(pids, (a_v, b_v, d_v))), "operations": [{"type": "curve", "axis": "x", "controls": [0.0, 0.0, round(c2, 5), round(c3, 5)]}]})
                c.edit("rig_deform", changes=p_changes)
                c.edit(
                    "physics_put", id=f"PolishSide{side}", name=f"Side Hair {side} (C-inf Silky Ribbon)", enabled=True,
                    inputs=[
                        {"parameter": "ParamAngleX", "weight": 44, "type": "x", "reflect": False},
                        {"parameter": "ParamAngleZ", "weight": 24, "type": "angle", "reflect": False},
                        {"parameter": "ParamBodyAngleX", "weight": 24, "type": "x", "reflect": False},
                        {"parameter": "ParamBodyAngleZ", "weight": 18, "type": "angle", "reflect": False},
                        {"parameter": "ParamBreath", "weight": 5, "type": "x", "reflect": False},
                    ],
                    outputs=[
                        {"parameter": pids[0], "vertex": 1, "scale": 0.90, "weight": 100, "reflect": False},
                        {"parameter": pids[1], "vertex": 2, "scale": 1.02, "weight": 100, "reflect": False},
                        {"parameter": pids[2], "vertex": 3, "scale": 1.12, "weight": 100, "reflect": False},
                    ],
                    segments=[
                        {"length": round(4.2 * fac, 3), "mobility": 0.72, "delay": round(0.88 * fac, 3), "acceleration": 0.96},
                        {"length": round(4.6 * fac, 3), "mobility": 0.76, "delay": round(0.94 * fac, 3), "acceleration": 0.92},
                        {"length": round(5.0 * fac, 3), "mobility": 0.80, "delay": round(1.00 * fac, 3), "acceleration": 0.88},
                    ],
                )
            print(f"POLISH: zeroed {n_zf} FrontFollow Z keys + authored C-inf side drapes & 3-seg silk physics", flush=True)

        c.call("project_save_as", {"state": c.state(), "path": str(out_proj)})
        steps.export_vts(c, export_dir)

    shutil.rmtree(work_dir, ignore_errors=True)

    # 8. Commercial physics curve + VTS EyeOpen lower bound (0.18) + 8px solid-border atlas bleed
    for p3 in export_dir.glob("*.physics3.json"):
        n_t = _tune_commercial_physics(p3)
        print(f"POLISH: tuned {n_t} commercial hair physics chains in {p3.name}", flush=True)

    clamp_rules = {
        "ParamAngleX":     (-30.0, 30.0, -30.0, 30.0, True),
        "ParamAngleY":     (-30.0, 30.0, -22.0, 20.0, True),
        "ParamAngleZ":     (-30.0, 30.0, -20.0, 20.0, True),
        "ParamBodyAngleX": (-30.0, 30.0,  -8.0,  8.0, True),
        "ParamBodyAngleY": (-30.0, 30.0,  -8.0,  8.0, True),
        "ParamBodyAngleZ": (-30.0, 30.0,  -8.0,  8.0, True),
        "ParamEyeLOpen":   ( 0.18, 0.85,   0.0,  1.0, True),
        "ParamEyeROpen":   ( 0.18, 0.85,   0.0,  1.0, True),
        "ParamMouthOpenY": ( 0.08, 0.75,   0.0,  1.0, True),
    }
    for vj in export_dir.glob("*.vtube.json"):
        d = json.loads(vj.read_text(encoding="utf-8"))
        for ps in d.get("ParameterSettings", []):
            out_id = ps.get("OutputLive2D")
            if out_id in clamp_rules:
                il, ih, ol, oh, cl = clamp_rules[out_id]
                ps["InputRangeLower"], ps["InputRangeUpper"] = il, ih
                ps["OutputRangeLower"], ps["OutputRangeUpper"] = ol, oh
                ps["ClampOutput"] = cl
        # Sanitize PSD2Live's invalid ScreenButton=0 (VTS uses -1 for none, 1..8 for buttons; 0 crashes ChangeToModel!)
        for hk in d.get("Hotkeys", []):
            tr = hk.get("Triggers")
            if isinstance(tr, dict) and tr.get("ScreenButton") == 0:
                tr["ScreenButton"] = -1
        vj.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")

    for tex in export_dir.rglob("texture_*.png"):
        _bleed_atlas(tex, radius=8, solid_alpha=24)
        print(f"POLISH: 8px solid-border atlas color bleed -> {tex.name}", flush=True)

    print(f"POLISH PASS: saved {out_proj} & exported to {export_dir}", flush=True)
    return out_proj
