"""Dynamic Character-Specific Layer Planner & Ratio-Padded Crop Builder (`pipeline-v1.5`).

Inspired by Live2D-AutoRig's `planner.py` + `planned_layers.py` (MIT), adapted cleanly for our
PSD2Live 3.8.2 pipeline and kept strictly generator-agnostic (works identically with Nano Banana 3,
GPT Image / Astra, or manual artist painting):

1. `prepare_plan_kit`: writes `portrait.png`, `source.json`, and `instructions.txt` (JSON contract
   for a vision LLM or designer to decide character-specific layers, multi-curtain hair splits,
   custom accessories, 0..1000 crop boxes, occlusion continuations, and finish modes).
2. `validate_plan`: verifies schema, unique names, valid 0..1000 boxes, and optional strand pivots.
3. `build_crop_jobs`: slices zero-stretch ratio-padded crops (`crops/001_<name>.png`) and emits
   `requests.json` with exact `(rect, offset, size)` mapping and native-RGBA coordinate-lock prompts.
4. `unpack_planned_parts`: strips transparent crop padding from returned RGBA PNGs in `parts/`,
   maps each part back to exact canvas `(left, top)` coordinates, and emits ready-to-use layer config.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re
from typing import Any

from PIL import Image, ImageOps

from lib.config import write_json
from lib.layer_fit import FIT_MODES

SUPPORTED_RATIOS = ((1, 1), (3, 2), (2, 3), (3, 4), (4, 3), (9, 16))

PLAN_CONTRACT_PROMPT = """You are a Live2D rigger inspecting a character front portrait (`portrait.png`).
Examine the silhouette, left-right asymmetry, hairstyle depth, occlusion, accessories, costume, and
requested motions. Derive the exact layer list THIS character actually needs — do NOT force a rigid
layer count when the design calls for multi-curtain hair (e.g. `back_strand_L/R`, `twintail_L/R`,
`ahoge`, `braid_L`) or custom accessories (`scarf_tip`, `ribbon_L/R`, `cape_back`).

Reply with ONE JSON object (no markdown fences) with keys:
- `rationale`: concise explanation of the splitting & occlusion strategy for this character.
- `layers`: array ordered from BACK to FRONT (increasing `draw_order`). Each object has:
  - `name`: unique ASCII identifier (`[A-Za-z][A-Za-z0-9_-]{0,62}`). Prefer standard PSD2Live 3.8.2 names:
    `back_hair`, `back_strand_R`, `back_strand_L`, `twintail_R`, `twintail_L`, `legs_lower`,
    `collar_back`, `hair_crown_back`, `body_inner`, `skirt`, `arm_R`, `arm_L`, `jacket_torso`,
    `ear_L`, `ear_R`, `face_base`, `cheek_blush`, `nose`, `eye_R/L_*`, `mouth_*`,
    `hair_shadow_face`, `brow_R`, `brow_L`, `hair_bangs_center`, `hair_bangs_side_R/L`,
    `hair_side_R/L`, `ahoge`, `hairpin_*`, `bow_head_R/L`. (Character left `_L` is viewer right.)
  - `box`: `[left, top, right, bottom]` on a `0..1000` scale relative to the full canvas.
    Use tight high-detail boxes (with generous continuation margins) for eyes, face, bangs, and small
    ornaments so generators have maximum pixels for fine brushwork; use broad boxes for full torso/back hair.
  - `draw_order`: integer back-to-front draw order (e.g. back_hair=10, back_strand=12/13, twintail=16/18,
    collar_back=35, body_inner=40, arms=52/54, jacket_torso=60, face_base=90, bangs_center=412,
    bangs_side=425/428, side_hair=435/438, ahoge=442, hairpins>=475, bows>=480).
  - `layer_tags`: PSD2Live 3.8.2 list tags (e.g. `["hair", "back"]`, `["hair", "front", "side", "left"]`,
    `["top"]`, `["arm", "right"]`, `["headwear", "left"]`).
  - `prompt`: exact isolation, hidden-continuation completion, and exclusion instructions for this layer.
  - `reason`: why this layer is split independently and what occlusion/motion it serves.
  - `finish`: `"keep"`, `"align"`, `"restore"`, or `"align_restore"` (use `"keep"` for alternate poses,
    translucent overlays, or deliberate redraws; `"align_restore"` for opaque visible parts to lock source colors).
  - Optional `physics`: `"auto"`, `"fixed"`, `"ribbon"` (C-inf scalp-locked silky ribbon), or `"pendulum"`
    (point-anchored root rotation + same-sign tip warp). For `"pendulum"`, include `pivot: [u, v]` in [0,1],
    optional `tip: [u, v]`, and `max_deg` in (0, 30].
"""


def _is_num(val: Any, lo: float, hi: float) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val) and lo <= val <= hi


def validate_plan(spec: dict[str, Any]) -> None:
    if not isinstance(spec, dict) or not isinstance(spec.get("layers"), list) or not spec["layers"]:
        raise ValueError("Plan must be a JSON object with a non-empty 'layers' list")
    if not isinstance(spec.get("rationale"), str) or not spec["rationale"].strip():
        raise ValueError("Plan must include a non-empty 'rationale'")

    seen: set[str] = set()
    for item in spec["layers"]:
        if not isinstance(item, dict):
            raise ValueError("Each layer entry must be a JSON object")
        name = item.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,62}", name):
            raise ValueError(f"Invalid layer identifier: {name!r}")
        if name.lower() in seen or name.lower() == "layer":
            raise ValueError(f"Duplicate or reserved layer name: {name!r}")
        seen.add(name.lower())

        box = item.get("box")
        if not isinstance(box, list) or len(box) != 4 or not all(_is_num(v, 0.0, 1000.0) for v in box):
            raise ValueError(f"{name}: 'box' must be 4 numbers in 0..1000")
        if box[0] >= box[2] or box[1] >= box[3]:
            raise ValueError(f"{name}: 'box' has non-positive area: {box}")

        finish = item.get("finish", "align_restore")
        if finish not in FIT_MODES:
            raise ValueError(f"{name}: invalid finish mode {finish!r} (expected one of {FIT_MODES})")

        for req_key in ("prompt", "reason"):
            if not isinstance(item.get(req_key), str) or not item[req_key].strip():
                raise ValueError(f"{name}: missing non-empty '{req_key}'")

        phys = item.get("physics", "auto")
        if phys not in ("auto", "fixed", "ribbon", "pendulum"):
            raise ValueError(f"{name}: invalid physics {phys!r}")
        if phys == "pendulum":
            piv = item.get("pivot")
            if not isinstance(piv, list) or len(piv) != 2 or not all(_is_num(v, 0.0, 1.0) for v in piv):
                raise ValueError(f"{name}: pendulum requires pivot [u, v] in [0, 1]")
            if "tip" in item:
                tip = item["tip"]
                if not isinstance(tip, list) or len(tip) != 2 or not all(_is_num(v, 0.0, 1.0) for v in tip) or tip == piv:
                    raise ValueError(f"{name}: tip must be [u, v] in [0, 1] distinct from pivot")
            if "max_deg" in item and not _is_num(item["max_deg"], 0.1, 30.0):
                raise ValueError(f"{name}: max_deg must be in (0, 30]")


def prepare_plan_kit(master_path: Path, plan_dir: Path, intent: str) -> dict[str, Any]:
    """Save normalized portrait.png, source.json fingerprint, and instructions.txt into `plan_dir`."""
    plan_dir.mkdir(parents=True, exist_ok=True)
    with Image.open(master_path) as orig:
        portrait = ImageOps.exif_transpose(orig).convert("RGBA")
    portrait.info.clear()
    w, h = portrait.size
    rgba_sha = hashlib.sha256(portrait.tobytes()).hexdigest()

    portrait_out = plan_dir / "portrait.png"
    portrait.save(portrait_out)
    source_meta = {
        "master_front": str(master_path.resolve()),
        "size": [w, h],
        "rgba_sha256": rgba_sha,
        "intent": intent,
    }
    write_json(plan_dir / "source.json", source_meta)

    instructions = (
        PLAN_CONTRACT_PROMPT.strip()
        + f"\n\nCanvas size: {w} x {h}\nRequested motion & detail intent: {intent}\n"
    )
    (plan_dir / "instructions.txt").write_text(instructions, encoding="utf-8")
    return source_meta


def build_crop_jobs(spec: dict[str, Any], plan_dir: Path) -> list[dict[str, Any]]:
    """Slice zero-stretch ratio-padded crops (`crops/`) and emit `requests.json`."""
    validate_plan(spec)
    portrait_path = plan_dir / "portrait.png"
    if not portrait_path.exists():
        raise FileNotFoundError(f"portrait.png missing in {plan_dir}; run prepare_plan_kit first")

    crops_dir = plan_dir / "crops"
    parts_dir = plan_dir / "parts"
    crops_dir.mkdir(parents=True, exist_ok=True)
    parts_dir.mkdir(parents=True, exist_ok=True)

    with Image.open(portrait_path) as source:
        src = source.convert("RGBA")
        width, height = src.size
        jobs: list[dict[str, Any]] = []
        for idx, layer in enumerate(spec["layers"], 1):
            name = layer["name"]
            x0, y0, x1, y1 = [
                int(round(n * side / 1000.0))
                for n, side in zip(layer["box"], (width, height, width, height))
            ]
            x0 = max(0, min(width - 2, x0))
            y0 = max(0, min(height - 2, y0))
            x1 = max(x0 + 2, min(width, x1))
            y1 = max(y0 + 2, min(height, y1))
            w, h = x1 - x0, y1 - y0

            # Pick nearest clean aspect ratio and pad WITHOUT stretching a single source pixel
            a, b = min(SUPPORTED_RATIOS, key=lambda p: abs(math.log((w * p[1]) / (h * p[0]))))
            unit = max(math.ceil(w / a), math.ceil(h / b))
            cw, ch = unit * a, unit * b
            dx, dy = (cw - w) // 2, (ch - h) // 2
            stem = f"{idx:03d}_{name}"

            canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
            canvas.paste(src.crop((x0, y0, x1, y1)), (dx, dy))
            canvas.save(crops_dir / f"{stem}.png")

            prompt = (
                "Canvas lock: preserve 100% of the exact framing, scale, pixel coordinates, "
                "and transparent blank margins of the supplied reference crop. Do not crop, zoom, "
                "rotate, or recenter.\n"
                "Output: a lossless RGBA PNG with a true 8-bit transparent background (alpha = 0 outside "
                "the requested part). No checkerboard, no solid white/green background, no drop shadow or labels.\n\n"
                f"Live2D layer '{name}' ({a}:{b} crop). {layer['prompt']}"
            )
            jobs.append({
                "name": name,
                "input": f"crops/{stem}.png",
                "output": f"{stem}.png",
                "rect": [x0, y0, x1, y1],
                "offset": [dx, dy],
                "size": [cw, ch],
                "draw_order": int(layer.get("draw_order", idx * 10)),
                "finish": layer.get("finish", "align_restore"),
                "layer_tags": layer.get("layer_tags", []),
                "physics": layer.get("physics", "auto"),
                "prompt": prompt,
            })

    write_json(plan_dir / "plan.json", spec)
    write_json(plan_dir / "requests.json", jobs)
    return jobs


def unpack_planned_parts(plan_dir: Path, out_parts_dir: Path) -> dict[str, Any]:
    """Unpad returned RGBA PNGs from `plan_dir/parts/` into tight canvas-positioned PNGs in `out_parts_dir`."""
    jobs = json.loads((plan_dir / "requests.json").read_text(encoding="utf-8"))
    spec = json.loads((plan_dir / "plan.json").read_text(encoding="utf-8"))
    by_name = {item["name"]: item for item in spec["layers"]}

    out_parts_dir.mkdir(parents=True, exist_ok=True)
    psd_layers: list[dict[str, Any]] = []
    layer_tags: dict[str, list[str]] = {}
    draw_orders: dict[str, int] = {}
    fit_overrides: dict[str, str] = {}
    strands: list[dict[str, Any]] = []
    missing: list[str] = []

    for job in jobs:
        name = job["name"]
        src_png = plan_dir / "parts" / job["output"]
        if not src_png.is_file():
            missing.append(job["output"])
            continue

        x0, y0, x1, y1 = job["rect"]
        dx, dy = job["offset"]
        cw, ch = job["size"]
        with Image.open(src_png) as im:
            padded = im.convert("RGBA")
            if padded.size != (cw, ch):
                padded = padded.resize((cw, ch), Image.Resampling.LANCZOS)
        piece = padded.crop((dx, dy, dx + (x1 - x0), dy + (y1 - y0)))
        bbox = piece.getchannel("A").point(lambda a: 255 if a > 7 else 0).getbbox()
        if not bbox:
            raise ValueError(f"{name}: returned image has no visible pixels inside planned rect")
        cropped = piece.crop(bbox)
        left, top = x0 + bbox[0], y0 + bbox[1]
        cropped.save(out_parts_dir / f"{name}.png")

        item = by_name.get(name, {})
        z = int(job.get("draw_order", 100))
        psd_layers.append({
            "name": name,
            "path": f"{name}.png",
            "left": left,
            "top": top,
            "w": cropped.width,
            "h": cropped.height,
            "draw_order": z,
        })
        if job.get("layer_tags"):
            layer_tags[name] = list(job["layer_tags"])
        draw_orders[name] = z
        if job.get("finish"):
            fit_overrides[name] = job["finish"]

        phys = item.get("physics", "auto")
        if phys in ("ribbon", "pendulum"):
            st: dict[str, Any] = {"layer": name, "mode": phys}
            for k in ("pivot", "tip", "max_deg", "tail_bend", "role"):
                if k in item:
                    st[k] = item[k]
            strands.append(st)

    result = {
        "unpacked": len(psd_layers),
        "missing": missing,
        "psd_layers": psd_layers,
        "layer_tags": layer_tags,
        "draw_order_overrides": draw_orders,
        "layer_fit_overrides": fit_overrides,
        "polish_strands": strands,
    }
    write_json(plan_dir / "unpacked_manifest.json", result)
    return result
