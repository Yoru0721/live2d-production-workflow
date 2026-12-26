"""Stage 2 Gate: Pre-rig asset audit (2K bounds, bilateral ear symmetry, hair/bow overlap X-ray, alpha hygiene)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from lib.config import resolve_path, write_json, WORKSPACE_ROOT


def _resolve_layer_map(cfg: dict[str, Any]) -> dict[str, tuple[Path, int, int]]:
    """Return {layer_name: (png_path, left, top)} from config + optional manifest."""
    parts_dir = Path(cfg["paths"]["parts_dir"]) if cfg["paths"].get("parts_dir") else None
    manifest_path = resolve_path(cfg["paths"].get("layers_manifest"), WORKSPACE_ROOT)
    out: dict[str, tuple[Path, int, int]] = {}

    if manifest_path and manifest_path.exists() and parts_dir:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        for p in raw.get("parts", raw if isinstance(raw, list) else []):
            pid = p["id"]
            png = parts_dir / f"{pid}.png"
            if png.exists():
                b = p.get("bounds", {})
                out[pid] = (png, int(b.get("x", 0)), int(b.get("y", 0)))

    for item in cfg.get("psd_layers", []):
        p = Path(item["path"])
        if not p.is_absolute() and parts_dir:
            p = (parts_dir / p).resolve()
        if p.exists():
            prev = out.get(item["name"])
            left = int(item.get("left", prev[1] if prev else 0))
            top = int(item.get("top", prev[2] if prev else 0))
            out[item["name"]] = (p, left, top)
    return out


def _opaque_canvas_bbox(png: Path, ox: int, oy: int, y_max: int | None = None) -> tuple[int, int, int, int, int]:
    arr = np.array(Image.open(png).convert("RGBA"))
    mask = arr[:, :, 3] > 30
    if y_max is not None:
        ys_grid = np.arange(arr.shape[0])[:, None] + oy
        mask &= ys_grid <= y_max
    ys, xs = np.where(mask)
    if len(xs) == 0:
        return (ox, ox, oy, oy, 0)
    return (int(xs.min() + ox), int(xs.max() + ox), int(ys.min() + oy), int(ys.max() + oy), int(len(xs)))


def run(cfg: dict[str, Any]) -> dict[str, Any]:
    out_dir = Path(cfg["paths"]["output_dir"]) / "audit"
    out_dir.mkdir(parents=True, exist_ok=True)
    canvas = cfg.get("canvas", {"width": 1728, "height": 2304})
    cw, ch = int(canvas["width"]), int(canvas["height"])
    layers = _resolve_layer_map(cfg)
    roles = cfg.get("audit", {})

    report: dict[str, Any] = {
        "canvas": [cw, ch],
        "layer_count": len(layers),
        "checks": {},
        "warnings": [],
        "ok": True,
    }

    # 1. Master front check
    mf = cfg["paths"].get("master_front")
    if mf and Path(mf).exists():
        with Image.open(mf) as im:
            report["checks"]["master_front"] = {"path": mf, "size": list(im.size)}
    else:
        report["warnings"].append("master_front.png not configured or missing (recommended ground-truth reference).")

    # 2. Bilateral ear symmetry check (relative to face centerline)
    face_name = roles.get("face_layer", "face_base")
    ear_r_name = roles.get("ear_r_layer", "ear_R")
    ear_l_name = roles.get("ear_l_layer", "ear_L")
    ear_y_max = roles.get("ear_lobe_ymax")
    if all(n in layers for n in (face_name, ear_r_name, ear_l_name)):
        fx0, fx1, fy0, fy1, _ = _opaque_canvas_bbox(*layers[face_name])
        fmid = 0.5 * (fx0 + fx1)
        rx0, rx1, ry0, ry1, _ = _opaque_canvas_bbox(*layers[ear_r_name], y_max=ear_y_max)
        lx0, lx1, ly0, ly1, _ = _opaque_canvas_bbox(*layers[ear_l_name], y_max=ear_y_max)
        dist_r = round(fmid - rx0, 1)
        dist_l = round(lx1 - fmid, 1)
        asym = round(abs(dist_l - dist_r), 1)
        tol = float(roles.get("ear_symmetry_tol_px", 3.0))
        ear_ok = asym <= tol
        report["checks"]["ear_symmetry"] = {
            "face_center_x": round(fmid, 1),
            "ear_R_dist": dist_r,
            "ear_L_dist": dist_l,
            "diff_px": asym,
            "pass": ear_ok,
        }
        if not ear_ok:
            report["warnings"].append(
                f"Ear asymmetry {asym}px exceeds {tol}px (ear_R={dist_r}px vs ear_L={dist_l}px)."
            )

    # 3. Anti-decapitation neck top check (body_inner top must extend above face chin!)
    body_name = roles.get("body_inner_layer", "body_inner")
    if body_name in layers and face_name in layers:
        _, _, _, face_chin_y, _ = _opaque_canvas_bbox(*layers[face_name])
        _, _, body_top_y, _, _ = _opaque_canvas_bbox(*layers[body_name])
        overlap_px = face_chin_y - body_top_y
        min_ov = int(roles.get("min_neck_chin_overlap_px", 25))
        neck_ok = overlap_px >= min_ov
        report["checks"]["neck_extension"] = {
            "face_chin_y": face_chin_y,
            "body_top_y": body_top_y,
            "overlap_px": overlap_px,
            "pass": neck_ok,
        }
        if not neck_ok:
            report["warnings"].append(
                f"Neck overlap above chin is only {overlap_px}px (< {min_ov}px); risk of decapitation on Y/Z pitch."
            )

    # 4. Generate hair & bow overlap X-ray image (visual sanity of bangs vs side hair vs bows)
    xray_names = [
        roles.get("bangs_layer", "hair_bangs"),
        roles.get("side_r_layer", "hair_side_R"),
        roles.get("side_l_layer", "hair_side_L"),
        roles.get("bow_r_layer", "bow_head_R"),
        roles.get("bow_l_layer", "bow_head_L"),
    ]
    if any(n in layers for n in xray_names):
        rx0, ry0, rx1, ry1 = roles.get("xray_crop", [520, 115, 1210, 760])
        rw, rh = rx1 - rx0, ry1 - ry0

        def place(name: str) -> np.ndarray:
            c = Image.new("RGBA", (rw, rh), (0, 0, 0, 0))
            if name in layers:
                png, ox, oy = layers[name]
                c.alpha_composite(Image.open(png).convert("RGBA"), (ox - rx0, oy - ry0))
            return np.array(c)[:, :, 3] > 20

        a_b = place(xray_names[0])
        a_s = place(xray_names[1]) | place(xray_names[2])
        a_w = place(xray_names[3]) | place(xray_names[4])
        hm = np.zeros((rh, rw, 4), dtype=np.uint8)
        hm[:, :] = [32, 35, 48, 255]
        hm[a_s] = [70, 200, 125, 255]
        hm[a_b] = [235, 236, 245, 255]
        hm[a_w] = [255, 165, 55, 255]
        hm[a_b & a_s] = [75, 210, 255, 255]
        hm[a_b & a_w] = [255, 55, 95, 255]
        im_hm = Image.fromarray(hm, "RGBA")
        ImageDraw.Draw(im_hm).text(
            (10, 8), "RED=bangs&bow | CYAN=bangs&side | GREEN=side | ORANGE=bow", fill=(255, 255, 255, 255)
        )
        xray_path = out_dir / "xray_hair_stack.png"
        im_hm.save(xray_path)
        report["checks"]["hair_bow_overlap_px"] = int((a_b & a_w).sum())
        report["checks"]["hair_side_overlap_px"] = int((a_b & a_s).sum())
        # Check for duplicate lower cheek locks (bangs overlapping side locks below eye midline y >= 500)
        y_cut_local = max(0, 500 - ry0)
        lower_dup_px = int((a_b[y_cut_local:, :] & a_s[y_cut_local:, :]).sum()) if y_cut_local < rh else 0
        report["checks"]["hair_lower_side_dup_px"] = lower_dup_px
        if lower_dup_px > 4500:
            report["warnings"].append(
                f"Duplicate lower side-hair locks in hair_bangs ({lower_dup_px}px overlap with hair_side_R/L at y>=500); "
                "deduplicate cheek strands from hair_bangs so hair sway never exposes a double-strand ghost."
            )
        report["xray_image"] = str(xray_path)

    # 5. Chroma-green spill & dirty fringe audit across ALL layers
    green_issues: dict[str, int] = {}
    for lname, (png, _, _) in layers.items():
        arr = np.array(Image.open(png).convert("RGBA"))
        a = arr[:, :, 3]
        edge = (a >= 10) & (a <= 245)
        if edge.any():
            r = arr[:, :, 0].astype(np.int16)
            g = arr[:, :, 1].astype(np.int16)
            b = arr[:, :, 2].astype(np.int16)
            green_spill = edge & ((g - np.maximum(r, b)) > 12) & (g > 60)
            cnt = int(green_spill.sum())
            if cnt >= 15:
                green_issues[lname] = cnt
    report["checks"]["green_fringe_layers"] = green_issues
    if green_issues:
        worst = ", ".join(f"{k}({v}px)" for k, v in sorted(green_issues.items(), key=lambda kv: -kv[1])[:6])
        report["warnings"].append(
            f"Chroma-green fringe detected on {len(green_issues)} layer(s): {worst}. "
            "Avoid green-screen matting on fine hair/lineart; use native transparent RGBA or clean despill+alpha-defringe."
        )

    # 6. Eye component contamination & stray-fragment check (calibrated against Shiro-v4 vs Shiro-v1)
    def _component_sizes(png: Path, alpha_thresh: int = 30) -> list[int]:
        arr = np.array(Image.open(png).convert("RGBA"))
        mask = arr[:, :, 3] > alpha_thresh
        h, w = mask.shape
        vis = np.zeros_like(mask)
        sizes: list[int] = []
        ys, xs = np.where(mask)
        for y0, x0 in zip(ys.tolist(), xs.tolist()):
            if vis[y0, x0]:
                continue
            st = [(y0, x0)]
            vis[y0, x0] = True
            n = 0
            while st:
                cy, cx = st.pop()
                n += 1
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not vis[ny, nx]:
                            vis[ny, nx] = True
                            st.append((ny, nx))
            if n >= 8:
                sizes.append(n)
        sizes.sort(reverse=True)
        return sizes

    eye_issues: dict[str, str] = {}
    for side in ("R", "L"):
        lash_up = f"eye_{side}_lashes_upper"
        lash_lo = f"eye_{side}_lashes_lower"
        iris_key = f"eye_{side}_iris"
        if lash_up in layers and iris_key in layers:
            p_up, ox, oy = layers[lash_up]
            ix0, ix1, iy0, iy1, _ = _opaque_canvas_bbox(*layers[iris_key])
            ih = max(1, iy1 - iy0)
            arr_up = np.array(Image.open(p_up).convert("RGBA"))
            ys, xs = np.where(arr_up[:, :, 3] > 30)
            cx, cy = xs + ox, ys + oy
            mid_iris_px = int(((cx >= ix0 - 2) & (cx <= ix1 + 2) & (cy >= iy0 + 0.35 * ih) & (cy <= iy1)).sum())
            comps_up = _component_sizes(p_up)
            stray_up = [c for c in comps_up[1:] if c >= 40]
            if mid_iris_px > 25 or stray_up:
                eye_issues[lash_up] = (
                    f"mid_iris_px={mid_iris_px} (limit 25), stray_components={stray_up}; "
                    "lashes_upper is contaminated by iris outline/shadow or stray scraps!"
                )
        if lash_lo in layers:
            p_lo, _, _ = layers[lash_lo]
            comps_lo = _component_sizes(p_lo)
            stray_lo = [c for c in comps_lo[1:] if c >= 40]
            if stray_lo:
                eye_issues[lash_lo] = (
                    f"stray_components={stray_lo} alongside main arc ({comps_lo[0]}px); "
                    "lashes_lower contains stray face/ear/lid scraps!"
                )
    report["checks"]["eye_cleanliness"] = {"pass": not eye_issues, "issues": eye_issues}
    for k, msg in eye_issues.items():
        report["warnings"].append(f"Eye contamination [{k}]: {msg}")

    # 7. Generate FULL named parts overview atlas (`all_parts_atlas.png`) for human sign-off before rigging
    ordered_names: list[tuple[int, str]] = []
    seen_names: set[str] = set()
    for idx_i, item in enumerate(cfg.get("psd_layers", [])):
        nm = item["name"]
        if nm in layers and nm not in seen_names:
            ordered_names.append((int(item.get("draw_order", idx_i * 10)), nm))
            seen_names.add(nm)
    for nm in sorted(layers.keys()):
        if nm not in seen_names:
            ordered_names.append((999, nm))
            seen_names.add(nm)
    ordered_names.sort(key=lambda t: (t[0], t[1]))

    if ordered_names:
        def _font(size: int, bold: bool = False):
            candidates = (
                ["C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/arialbd.ttf"]
                if bold
                else ["C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/arial.ttf"]
            )
            for fp in candidates:
                if Path(fp).exists():
                    try:
                        return ImageFont.truetype(fp, size)
                    except Exception:
                        pass
            return ImageFont.load_default()

        f_hdr = _font(24, bold=True)
        f_sub = _font(15, bold=False)
        f_name = _font(17, bold=True)
        f_meta = _font(12, bold=False)

        cols = 6
        tile_w, tile_h = 320, 320
        header_h = 74
        rows = (len(ordered_names) + cols - 1) // cols
        atlas = Image.new("RGBA", (cols * tile_w, header_h + rows * tile_h), (20, 23, 33, 255))
        ad = ImageDraw.Draw(atlas)
        ad.text(
            (18, 12),
            f"FULL PARTS SIGN-OFF ATLAS — {cfg.get('character_id', 'character')} ({len(ordered_names)} layers, back -> front)",
            fill=(242, 246, 255, 255),
            font=f_hdr,
        )
        ad.text(
            (18, 44),
            "Review every tile BEFORE rigging. Reference any part by #NN or layer name for targeted revision. Left = dark slate | Right = light checkerboard",
            fill=(165, 185, 218, 255),
            font=f_sub,
        )

        # Pre-build a reusable split dark/light-checkerboard tile backdrop
        inner_w, inner_h = tile_w - 16, tile_h - 62
        tile_bg = Image.new("RGBA", (inner_w, inner_h), (38, 42, 56, 255))
        tbd = ImageDraw.Draw(tile_bg)
        mid_x = inner_w // 2
        cell = 12
        for cy in range(0, inner_h, cell):
            for cx in range(mid_x, inner_w, cell):
                c_fill = (232, 236, 244, 255) if ((cx // cell + cy // cell) % 2 == 0) else (208, 214, 226, 255)
                tbd.rectangle([cx, cy, min(inner_w - 1, cx + cell - 1), min(inner_h - 1, cy + cell - 1)], fill=c_fill)

        for idx, (z_ord, k) in enumerate(ordered_names):
            png, ox, oy = layers[k]
            im = Image.open(png).convert("RGBA")
            r_idx, c_idx = divmod(idx, cols)
            tx, ty = c_idx * tile_w, header_h + r_idx * tile_h
            ad.rectangle([tx + 4, ty + 4, tx + tile_w - 5, ty + tile_h - 5], fill=(28, 32, 46, 255), outline=(62, 72, 98, 255))
            ad.text((tx + 12, ty + 8), f"#{idx + 1:02d}  {k}", fill=(135, 240, 210, 255), font=f_name)
            ad.text((tx + 12, ty + 31), f"z={z_ord}  {im.width}x{im.height}  @({ox},{oy})", fill=(175, 188, 212, 255), font=f_meta)
            bx, by = tx + 8, ty + 52
            atlas.paste(tile_bg, (bx, by))
            avail_w, avail_h = inner_w - 16, inner_h - 16
            scale = min(avail_w / max(1, im.width), avail_h / max(1, im.height), 4.0)
            nw, nh = max(1, int(round(im.width * scale))), max(1, int(round(im.height * scale)))
            resized = im.resize((nw, nh), Image.Resampling.NEAREST if scale >= 2.0 else Image.Resampling.LANCZOS)
            px = bx + (inner_w - nw) // 2
            py = by + (inner_h - nh) // 2
            atlas.alpha_composite(resized, (px, py))

        atlas_path = out_dir / "all_parts_atlas.png"
        atlas.save(atlas_path)
        report["all_parts_atlas"] = str(atlas_path)

    # 8. Generate focused eye/brow/side-hair closeup sheet (`parts_closeup_sheet.png`)
    inspect_keys = [
        "eye_R_lashes_upper", "eye_R_iris", "eye_R_sclera", "eye_R_lashes_lower",
        "eye_L_lashes_upper", "eye_L_iris", "eye_L_sclera", "eye_L_lashes_lower",
        "eye_R_crease", "eye_L_crease", "eye_R_closed", "eye_L_closed",
        "brow_R", "brow_L", "hair_side_R", "hair_side_L",
    ]
    present = [k for k in inspect_keys if k in layers]
    if present:
        cols, tile_w, tile_h = 4, 340, 320
        rows = (len(present) + cols - 1) // cols
        sheet = Image.new("RGBA", (cols * tile_w, rows * tile_h + 44), (24, 27, 38, 255))
        draw = ImageDraw.Draw(sheet)
        draw.text(
            (14, 12),
            "ISOLATED PART HYGIENE SHEET (check: clean lashes, smooth iris, zero green/dark fringe, tapered side hair)",
            fill=(235, 240, 255, 255),
        )
        for idx, k in enumerate(present):
            png, _, _ = layers[k]
            im = Image.open(png).convert("RGBA")
            r_idx, c_idx = divmod(idx, cols)
            tx, ty = c_idx * tile_w, 44 + r_idx * tile_h
            # Split tile background: left half dark slate, right half light gray (exposes BOTH dark & light fringe!)
            draw.rectangle([tx + 6, ty + 28, tx + tile_w // 2, ty + tile_h - 6], fill=(38, 42, 56, 255))
            draw.rectangle([tx + tile_w // 2, ty + 28, tx + tile_w - 6, ty + tile_h - 6], fill=(228, 232, 240, 255))
            draw.text((tx + 10, ty + 6), f"{k} ({im.width}x{im.height})", fill=(150, 230, 205, 255))
            avail_w, avail_h = tile_w - 24, tile_h - 46
            scale = min(avail_w / max(1, im.width), avail_h / max(1, im.height), 4.0)
            nw, nh = max(1, int(round(im.width * scale))), max(1, int(round(im.height * scale)))
            resized = im.resize((nw, nh), Image.Resampling.NEAREST if scale >= 2.0 else Image.Resampling.LANCZOS)
            px = tx + (tile_w - nw) // 2
            py = ty + 28 + (tile_h - 34 - nh) // 2
            sheet.alpha_composite(resized, (px, py))
        sheet_path = out_dir / "parts_closeup_sheet.png"
        sheet.save(sheet_path)
        report["parts_closeup_sheet"] = str(sheet_path)

    # 9. Cross-layer duplicate hair detection (Gate 2b) & blunt scissor-cut scan (Gate 2)
    from stages.verify_hair_split import detect_blunt_cut_edges, detect_duplicate_hair_layers

    hair_masks: dict[str, np.ndarray] = {}
    blunt_hits: list[dict[str, Any]] = []
    for k, (png, ox, oy) in layers.items():
        if not (k.startswith("hair_") or k == "back_hair"):
            continue
        if "shadow" in k or "translucent" in k or "crown" in k:
            continue
        im_arr = np.asarray(Image.open(png).convert("RGBA"), dtype=np.uint8)
        h_p, w_p = im_arr.shape[:2]
        full = np.zeros((ch, cw), dtype=bool)
        y1 = min(ch, oy + h_p)
        x1 = min(cw, ox + w_p)
        if y1 > oy and x1 > ox:
            full[oy:y1, ox:x1] = im_arr[: y1 - oy, : x1 - ox, 3] > 20
        hair_masks[k] = full
        b_res = detect_blunt_cut_edges(im_arr)
        if b_res["max_flat_run"] >= 45 and k not in ("hair_bangs_side_L", "hair_bangs_side_R"):
            blunt_hits.append({"layer": k, "blunt_px": b_res["blunt_edge_px"], "max_flat_run": b_res["max_flat_run"]})

    dup_hair = detect_duplicate_hair_layers(hair_masks, max_iou=0.35)
    report["checks"]["duplicate_hair"] = dup_hair
    report["checks"]["blunt_hair_cuts"] = blunt_hits
    for dh in dup_hair:
        report["warnings"].append(
            f"Duplicate hair layers detected: {dh['layer_a']} vs {dh['layer_b']} "
            f"(IoU={dh['iou']*100:.1f}%, {dh['inter_px']}px overlap). Remove duplicate or reshape distinct depth layer!"
        )
    for bh in blunt_hits:
        report["warnings"].append(
            f"Blunt unstroked scissor cut detected on {bh['layer']} "
            f"(max_flat_run={bh['max_flat_run']}px, total={bh['blunt_px']}px). Regenerate with complete tapered strand outlines!"
        )

    # 10. Rest-composite 5x difference heatmap & per-layer visible MAE ranking (v1.5)
    if mf and Path(mf).exists() and ordered_names:
        from lib.layer_fit import build_diff_heatmap

        rest_hidden = {
            "cheek_blush", "eye_L_closed", "eye_R_closed",
            "mouth_cavity", "mouth_tongue", "mouth_teeth", "mouth_lip_open", "mouth_pout",
        }
        vis_override = {item["name"]: item.get("visible") for item in cfg.get("psd_layers", [])}
        comp_layers: list[tuple[str, Image.Image, int, int, bool]] = []
        for _, k in ordered_names:
            png, ox, oy = layers[k]
            v_cfg = vis_override.get(k)
            is_vis = (bool(v_cfg) if v_cfg is not None else (k not in rest_hidden))
            comp_layers.append((k, Image.open(png).convert("RGBA"), ox, oy, is_vis))

        mae_limit = float(roles.get("max_rest_global_mae", 8.0))
        diff_res = build_diff_heatmap(
            Image.open(mf).convert("RGBA"),
            comp_layers,
            out_dir / "rest_5x_diff_heatmap.jpg",
            mae_limit=mae_limit,
        )
        report["checks"]["rest_composite_diff"] = {
            "global_mae": diff_res["global_mae"],
            "fg_mae": diff_res["fg_mae"],
            "head_mae": diff_res["head_mae"],
            "pct_pixels_le8": diff_res["pct_pixels_le8"],
            "fg_pct_le10": diff_res["fg_pct_le10"],
            "mae_gate_passed": diff_res["mae_gate_passed"],
            "top_visible_regions": diff_res["visible_regions"][:10],
        }
        report["rest_5x_diff_heatmap"] = diff_res["heatmap_path"]
        if not diff_res["mae_gate_passed"]:
            top_str = ", ".join(f"{r['name']}({r['mae']:.1f})" for r in diff_res["visible_regions"][:4])
            report["warnings"].append(
                f"Rest composite global MAE={diff_res['global_mae']:.2f} exceeds {mae_limit:.1f} "
                f"(fg={diff_res['fg_mae']:.2f}, head={diff_res['head_mae']:.2f}; worst: {top_str}). "
                "Inspect rest_5x_diff_heatmap.jpg or run `fit-layers` / `pack-psd --fit`!"
            )

    write_json(out_dir / "audit_report.json", report)
    print(f"AUDIT DONE: {len(layers)} layers, warnings={len(report['warnings'])}, report={out_dir / 'audit_report.json'}", flush=True)
    for w in report["warnings"]:
        print("  [WARN]", w, flush=True)
    return report
