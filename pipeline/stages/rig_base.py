"""Stage 3a: PSD -> PSD2Live base auto-rig (no LangCore Studio dependency!).

Opens a canonical layered .psd in PSD2Live, applies semantic layer tags from character config,
runs rig_generate + bake + readable ID normalization, saves <char>-base.psd2live, and exports VTS files.
"""
from __future__ import annotations

from pathlib import Path
import shutil
from typing import Any

from lib.config import write_json
from lib.p2l_bridge import setup_vts_kit


def run(cfg: dict[str, Any]) -> Path:
    setup_vts_kit(cfg)
    from p2l_session import session  # type: ignore
    from p2l_review import paged  # type: ignore
    import kit_paths  # type: ignore
    import p2l_steps as steps  # type: ignore

    psd_path = Path(cfg["paths"]["psd_path"]).resolve()
    if not psd_path.exists():
        raise FileNotFoundError(f"Canonical PSD missing (run `pack-psd` first): {psd_path}")

    out_root = Path(cfg["paths"]["output_dir"]) / "base_rig"
    work_dir = out_root / "work"
    export_dir = out_root / "export"
    for d in (work_dir, export_dir):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)

    tag_map: dict[str, list[str]] = cfg.get("layer_tags", {})
    variant_map: dict[str, list[str]] = cfg.get("layer_variants", {})
    draw_orders: dict[str, int] = cfg.get("draw_order_overrides", {})

    proj_out = out_root / f"{cfg['character_id']}-base.psd2live"
    with session(work_dir, kit_paths.find_psd2live(), timeout=300) as c:
        c.call("project_import_psd", {
            "state": c.state(),
            "path": str(psd_path),
            "discard_unsaved": True,
            "modifiers": "recommended",
        })

        # Apply semantic tags from config directly (zero dependency on LangCore Studio parts.json!)
        layers = paged(c, "layers")
        grouped: dict[tuple[str, ...], list[str]] = {}
        tagged_log = []
        for ly in layers:
            nm = ly["name"]
            tags = tag_map.get(nm)
            if tags:
                grouped.setdefault(tuple(tags), []).append(ly["id"])
                tagged_log.append({"layer": nm, "tags": tags})
        for tags_t, ids in grouped.items():
            c.edit("layer_tag", layer_ids=ids, set=list(tags_t))
        for ly in layers:
            if ly["name"] in variant_map:
                kind, param = variant_map[ly["name"]]
                c.edit("layer_set_variant", layer_id=ly["id"], variant=kind, parameter=param)

        c.edit("rig_generate")
        steps.bake(c)
        steps.plain_ids(c)

        meshes = steps.meshes_by_layer(c)
        steps.rig_pout(c, meshes)

        # Apply commercial draw-order overrides (e.g., hair_bangs < hair_side < hairpin < bows, collar_back < body_inner)
        if draw_orders:
            mesh_by_name = steps.meshes_by_layer(c)
            edits = []
            for lname, order in draw_orders.items():
                if lname in mesh_by_name:
                    edits.append({"action": "static", "kind": "mesh", "id": mesh_by_name[lname], "draw_order": int(order)})
            if edits:
                c.edit("rig_edit_structure", edits=edits)

        c.call("project_save_as", {"state": c.state(), "path": str(proj_out)})
        losses = steps.export_vts(c, export_dir)
        write_json(out_root / "tags_applied.json", tagged_log)
        write_json(out_root / "mesh_map.json", steps.meshes_by_layer(c))
        write_json(out_root / "losses.json", losses)

    shutil.rmtree(work_dir, ignore_errors=True)
    print(f"RIG_BASE PASS: saved {proj_out} (exported to {export_dir})", flush=True)
    return proj_out
