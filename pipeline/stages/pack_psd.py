"""Stage 1->2 Bridge: Pack layered RGBA PNGs into a standard bottom-to-top layered .psd."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PIL import Image

from lib.config import resolve_path, WORKSPACE_ROOT
from lib.psd_writer import PsdLayer, write_layered_psd


def _load_layers_from_config(cfg: dict[str, Any]) -> list[PsdLayer]:
    """Load ordered bottom-to-top layers from cfg['psd_layers'] or a bounds manifest."""
    psd_spec = cfg.get("psd_layers", [])
    parts_dir = Path(cfg["paths"]["parts_dir"]) if cfg["paths"].get("parts_dir") else None
    manifest_path = resolve_path(cfg["paths"].get("layers_manifest"), WORKSPACE_ROOT)

    manifest_bounds: dict[str, dict[str, Any]] = {}
    if manifest_path and manifest_path.exists():
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        for p in raw.get("parts", raw if isinstance(raw, list) else []):
            if isinstance(p, dict) and "id" in p:
                manifest_bounds[p["id"]] = p

    entries: list[tuple[int, int, dict[str, Any]]] = []
    if psd_spec:
        for idx, item in enumerate(psd_spec):
            entries.append((int(item.get("draw_order", idx * 10)), idx, item))
    elif manifest_bounds and parts_dir:
        for idx, (pid, p) in enumerate(manifest_bounds.items()):
            png = parts_dir / f"{pid}.png"
            if png.exists():
                b = p.get("bounds", {})
                entries.append((
                    int(p.get("zIndex", idx)),
                    idx,
                    {
                        "name": pid,
                        "path": str(png),
                        "left": int(b.get("x", 0)),
                        "top": int(b.get("y", 0)),
                        "opacity": int(round(float(p.get("opacity", 1.0)) * 255)),
                        "visible": bool(p.get("visible", True)),
                    },
                ))
    else:
        raise ValueError("Provide either `psd_layers` in config or `paths.parts_dir` + `paths.layers_manifest`.")

    # Sort bottom-to-top by draw_order
    entries.sort(key=lambda t: (t[0], t[1]))
    layers: list[PsdLayer] = []
    for _, _, item in entries:
        p = Path(item["path"])
        if not p.is_absolute() and parts_dir:
            p = (parts_dir / p).resolve()
        if not p.exists():
            raise FileNotFoundError(f"Layer PNG missing for '{item['name']}': {p}")
        im = Image.open(p).convert("RGBA")
        # Fall back to manifest bounds if left/top not explicitly given
        mb = manifest_bounds.get(item["name"], {}).get("bounds", {})
        left = int(item.get("left", mb.get("x", 0)))
        top = int(item.get("top", mb.get("y", 0)))
        opacity = int(item.get("opacity", 255))
        visible = bool(item.get("visible", True))
        blend_mode = str(item.get("blend_mode", "normal"))
        layers.append(PsdLayer(name=item["name"], image=im, left=left, top=top, opacity=opacity, visible=visible, blend_mode=blend_mode))
    return layers


def run(cfg: dict[str, Any], out_psd: Path | None = None, apply_fit: bool | None = None) -> Path:
    canvas = cfg.get("canvas", {"width": 1728, "height": 2304})
    cw, ch = int(canvas["width"]), int(canvas["height"])
    target = out_psd or Path(cfg["paths"]["psd_path"])

    use_fit = bool(cfg.get("layer_fit", {}).get("enabled", False)) if apply_fit is None else bool(apply_fit)
    if use_fit:
        from lib.layer_fit import fit_configured_layers

        fitted, summary = fit_configured_layers(cfg, save_fitted_pngs=True)
        layers = [
            PsdLayer(name=n, image=im, left=l, top=t, opacity=op, visible=vis, blend_mode=bm)
            for n, im, l, t, op, vis, bm in fitted
        ]
        b, a = summary["before"], summary["after"]
        print(
            f"PACK_PSD layer_fit: restored={summary['total_restored_pixels']:,} px, "
            f"aligned={len(summary['aligned_layers'])}, "
            f"fg_MAE {b['fg_mae']:.2f} -> {a['fg_mae']:.2f}, head_MAE {b['head_mae']:.2f} -> {a['head_mae']:.2f}",
            flush=True,
        )
    else:
        layers = _load_layers_from_config(cfg)
    if not layers:
        raise RuntimeError("No layers resolved to pack into PSD.")

    write_layered_psd(target, cw, ch, layers)

    # Sanity-verify the PSD composite opens cleanly in PIL with exact canvas dimensions
    with Image.open(target) as check_im:
        assert check_im.size == (cw, ch), f"PSD size mismatch: {check_im.size} != {(cw, ch)}"
    size_mb = target.stat().st_size / 1e6
    print(f"PACK_PSD PASS: {target} ({cw}x{ch}, {len(layers)} layers, {size_mb:.2f} MB, PIL verified)", flush=True)
    return target
