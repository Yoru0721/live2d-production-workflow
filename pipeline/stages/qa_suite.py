"""Stage 4a: 5-Gate Automated Numerical QA Suite.

Validates a finished Cubism 4 / VTube Studio model folder against all commercial gates:
  Gate 1: Texture atlas color bleed (`ring0 >= 95%` via texture_check.py)
  Gate 2: Core structural integrity (`core_check.mjs`: ok=true, 0 missing files, 0 unmapped outputs)
  Gate 3: Toggle / blink / mouth checks (`toggle_check.mjs`, when toggle_checks JSON configured)
  Gate 4: Hair spine smoothness (`max|d2|`, `signFlips`) + 0 flipped triangles across extreme X/Y/Z/Sway combos
  Gate 5: Surface-locked attachment drift check (`max_drift <= threshold_px`, default 0.5px)
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
from typing import Any

from lib.config import write_json
from lib.p2l_bridge import core_js_path, setup_vts_kit


def _extract_json(text: str) -> Any:
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.strip().startswith(("{", "[")):
            try:
                return json.loads("\n".join(lines[i:]))
            except ValueError:
                continue
    raise ValueError(f"No JSON found in tool output:\n{text[-800:]}")


def run(cfg: dict[str, Any], model_dir: Path | None = None) -> dict[str, Any]:
    vts_kit_lib, _ = setup_vts_kit(cfg)
    target = (model_dir or Path(cfg["paths"]["model_dir"])).resolve()
    out_dir = Path(cfg["paths"]["output_dir"]) / "qa"
    out_dir.mkdir(parents=True, exist_ok=True)
    qa_cfg = cfg.get("qa", {})
    core_js = core_js_path(cfg)

    summary: dict[str, Any] = {"model_dir": str(target), "gates": {}, "ok": True}

    # Gate 1: Atlas bleed check across all textures referenced by model3.json
    model3_file = next(target.glob("*.model3.json"))
    model3 = json.loads(model3_file.read_text(encoding="utf-8"))
    textures = [target / t for t in model3["FileReferences"]["Textures"]]
    atlas_json = out_dir / "atlas_check.json"
    subprocess.run(
        [sys.executable, str(vts_kit_lib / "texture_check.py"), *[str(t) for t in textures], "--atlas", "--json", str(atlas_json)],
        check=False,
    )
    atlas_res = json.loads(atlas_json.read_text(encoding="utf-8"))
    min_ring0 = float(qa_cfg.get("min_atlas_ring0_pct", 95.0))
    atlas_ok = all(r.get("ring0_nonzero_pct", 0.0) >= min_ring0 for r in atlas_res)
    summary["gates"]["atlas_bleed"] = {
        "pass": atlas_ok,
        "min_required_pct": min_ring0,
        "textures": [{k: r.get(k) for k in ("file", "ring0_nonzero_pct", "dark_fringe_px")} for r in atlas_res],
    }

    # Gate 2: Core structural check
    core_raw = subprocess.check_output(
        ["node", str(vts_kit_lib / "core_check.mjs"), str(core_js), str(target)], encoding="utf-8"
    )
    core_res = _extract_json(core_raw)
    core_ok = bool(
        core_res.get("ok")
        and not any(core_res.get(k) for k in ("missingFiles", "physicsIdsNotInModel", "expressionIdsNotInModel", "groupIdsNotInModel"))
        and not core_res.get("vtube", {}).get("unmappedOutputs")
    )
    summary["gates"]["core_check"] = {
        "pass": core_ok,
        "parameters": core_res.get("parameters"),
        "drawables": core_res.get("drawables"),
        "physicsGroups": core_res.get("physicsGroups"),
        "hotkeys": core_res.get("vtube", {}).get("hotkeys"),
    }
    write_json(out_dir / "core_check.json", core_res)

    # Gate 3: Toggle checks (optional if toggle_checks path exists)
    tc_path = cfg["paths"].get("toggle_checks")
    if tc_path and Path(tc_path).exists():
        tog_raw = subprocess.check_output(
            ["node", str(vts_kit_lib / "toggle_check.mjs"), str(core_js), str(target), str(tc_path)], encoding="utf-8"
        )
        tog_res = _extract_json(tog_raw)
        tog_ok = all(not r.get("error") for r in tog_res)
        summary["gates"]["toggle_check"] = {"pass": tog_ok, "checked": len(tog_res)}
        write_json(out_dir / "toggle_check.json", tog_res)

    # Gates 4 & 5: Deep Cubism Core spine waviness, 0 flipped triangles, attachment surface drift
    deep_payload = {
        "ppu": cfg.get("canvas", {}).get("width", 1728),
        "canvas_w": cfg.get("canvas", {}).get("width", 1728),
        "y_offset": qa_cfg.get("cubism_y_offset", 283),
        "hair_meshes": qa_cfg.get("hair_meshes", []),
        "attachments": cfg.get("attachments", []),
    }
    deep_script = Path(__file__).resolve().parent.parent / "lib" / "deep_qa.mjs"
    deep_raw = subprocess.check_output(
        ["node", str(deep_script), str(vts_kit_lib / "core_load.mjs"), str(core_js), str(target), json.dumps(deep_payload)],
        encoding="utf-8",
    )
    deep_res = _extract_json(deep_raw)
    write_json(out_dir / "deep_qa.json", deep_res)

    max_z_d2 = float(qa_cfg.get("max_hair_z_d2_px", 2.2))
    max_x_d2 = float(qa_cfg.get("max_hair_x_d2_px", 0.8))
    max_att_px = float(qa_cfg.get("max_attachment_drift_px", 0.5))

    hair_ok = deep_res["totalFlippedTriangles"] == 0 and all(
        rec["Z_pos18"].get("maxAbsD2", 0) <= max_z_d2
        and rec["Z_neg18"].get("maxAbsD2", 0) <= max_z_d2
        and rec["X_neg30"].get("maxAbsD2", 0) <= max_x_d2
        and rec["X_pos30"].get("maxAbsD2", 0) <= max_x_d2
        for rec in deep_res["hair"].values()
        if not rec["Z_pos18"].get("missing")
    )
    summary["gates"]["hair_smoothness_and_flips"] = {
        "pass": hair_ok,
        "totalFlippedTriangles": deep_res["totalFlippedTriangles"],
        "hair": deep_res["hair"],
    }

    att_ok = all(
        rec.get("maxDriftPx", 0) <= max_att_px
        for rec in deep_res["attachments"].values()
        if not rec.get("missing")
    )
    summary["gates"]["attachment_sync"] = {
        "pass": att_ok,
        "max_allowed_px": max_att_px,
        "attachments": deep_res["attachments"],
    }

    summary["ok"] = all(g["pass"] for g in summary["gates"].values())
    write_json(out_dir / "qa_summary.json", summary)

    print("=== PIPELINE QA SUMMARY ===", flush=True)
    for gname, gval in summary["gates"].items():
        status = "PASS" if gval["pass"] else "FAIL"
        print(f"  [{status}] {gname}", flush=True)
    print(f"OVERALL QA: {'PASS' if summary['ok'] else 'FAIL'} -> {out_dir / 'qa_summary.json'}", flush=True)
    if not summary["ok"]:
        raise RuntimeError(f"QA gate failed! Inspect {out_dir / 'qa_summary.json'}")
    return summary
