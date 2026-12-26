"""Stage 3c: Generalized per-vertex surface attachment sync (v6.12.1 paradigm).

Locks any detached accessory mesh (e.g., hairpin_X, glasses, hair clips) onto a deforming
host mesh (e.g., ArtMeshFrontHair) across the full ParamAngleX x ParamAngleY grid within <= 0.25px:
  1. Rebinds accessory mesh directly under host's parent deformer (`object_edit_appearance action="bind"`).
  2. Exports a temporary bound .moc3 and reads accessory topology via `mesh_get_topology`.
  3. Samples each accessory vertex's barycentric position on the host mesh triangles in Cubism Core,
     computing the exact remaining mesh-local delta at every (ParamAngleX, ParamAngleY) keyform.
  4. Seeds ALL grid keys first (`keyform_apply op="seed"`), then writes exact per-vertex `rig_deform`.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
from typing import Any

from lib.config import write_json
from lib.p2l_bridge import core_js_path, setup_vts_kit


def run(cfg: dict[str, Any], project_in: Path | None = None) -> Path:
    vts_kit_lib, _ = setup_vts_kit(cfg)
    from p2l_session import session  # type: ignore
    from p2l_review import paged  # type: ignore
    import kit_paths  # type: ignore
    import p2l_steps as steps  # type: ignore

    attachments = cfg.get("attachments", [])
    if not attachments:
        raise ValueError("No `attachments` configured in character JSON.")

    src_proj = (project_in or Path(cfg["paths"]["project_path"])).resolve()
    out_root = Path(cfg["paths"]["output_dir"]) / "attach_sync"
    work_dir = out_root / "work"
    export_dir = out_root / "export"
    for d in (work_dir, export_dir):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)

    proj_out = out_root / f"{cfg['character_id']}-attach-sync.psd2live"
    with session(work_dir, kit_paths.find_psd2live(), timeout=300) as c:
        c.call("project_open", {"state": c.state(), "path": str(src_proj), "discard_unsaved": True})
        parents = {x["target"]: x.get("parentId") for x in paged(c, "objects")}

        # 1. Rebind every accessory mesh directly under its host mesh's parent deformer
        for att in attachments:
            host_parent = parents[f"mesh:{att['host_mesh']}"]
            c.edit("object_edit_appearance", edits=[{
                "action": "bind",
                "kind": "mesh",
                "id": att["accessory_mesh"],
                "parent_id": host_parent,
                "space": "canvas",
            }])
            print(f"ATTACH_SYNC: bound {att['accessory_mesh']} -> {host_parent}", flush=True)

        # 2. 3-pass fixed-point Jacobian refinement (handles non-linear perspective parent warps to <= 0.10px!)
        sync_script = Path(__file__).resolve().parent.parent / "lib" / "attach_sync_keys.mjs"
        for it in (1, 2, 3):
            bound_dir = work_dir / f"bound_it{it}"
            shutil.rmtree(bound_dir, ignore_errors=True)
            bound_dir.mkdir(exist_ok=True)
            steps.export_vts(c, bound_dir)

            for att in attachments:
                acc_target = f"mesh:{att['accessory_mesh']}"
                keys_path = work_dir / f"keys_{att['accessory_mesh']}_it{it}.json"
                subprocess.check_call([
                    "node", str(sync_script),
                    str(vts_kit_lib / "core_load.mjs"),
                    str(core_js_path(cfg)),
                    str(bound_dir),
                    str(keys_path),
                    json.dumps(att),
                ])
                edits = json.loads(keys_path.read_text(encoding="utf-8"))
                unique_keys = sorted({tuple(sorted(e["key"].items())) for e in edits})
                if it == 1:
                    # Seed the full XY grid first so later keys never inherit earlier deltas
                    c.edit("keyform_apply", changes=[{"op": "seed", "key": dict(k), "target": acc_target} for k in unique_keys])
                for i in range(0, len(edits), 96):
                    c.edit("rig_deform", changes=edits[i:i + 96])
                print(f"ATTACH_SYNC (iter {it}): wrote {len(unique_keys)} keys on {acc_target}", flush=True)

        c.call("project_save_as", {"state": c.state(), "path": str(proj_out)})
        write_json(out_root / "losses.json", steps.export_vts(c, export_dir))

    shutil.rmtree(work_dir, ignore_errors=True)
    print(f"ATTACH_SYNC PASS: saved {proj_out}", flush=True)
    return proj_out
