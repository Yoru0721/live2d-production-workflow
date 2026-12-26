"""Stage 0.5: Dynamic Character-Specific Layer Planning (`plan-layers`).

Generator-agnostic planning stage (works with Nano Banana 3, Astra / GPT Image, or hand-painting):
  1. Default: prepares `output_dir/plan/portrait.png` + `instructions.txt` for dynamic layer planning.
  2. `--plan <plan.json>`: validates the plan and slices zero-stretch ratio-padded crops (`crops/`)
     + `requests.json` ready for any transparent PNG generator.
  3. `--unpack`: strips crop padding from returned RGBA PNGs in `plan/parts/` and writes canvas-aligned
     part PNGs + `unpacked_manifest.json` ready to wire into the character config.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from lib.config import resolve_path, WORKSPACE_ROOT
from lib.layer_planner import build_crop_jobs, prepare_plan_kit, unpack_planned_parts


def run(
    cfg: dict[str, Any],
    intent: str | None = None,
    plan_json: Path | None = None,
    unpack: bool = False,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    mf_str = cfg.get("paths", {}).get("master_front")
    mf_path = resolve_path(mf_str, WORKSPACE_ROOT) if mf_str else None
    if not mf_path or not mf_path.exists():
        raise FileNotFoundError(f"master_front.png required for plan-layers: {mf_str}")

    plan_dir = out_dir or (Path(cfg["paths"]["output_dir"]) / "plan")
    goal = intent or cfg.get("plan_intent") or "VTube Studio character rig: clean blinks, speech, head turns, and layered hair motion."

    meta = prepare_plan_kit(mf_path, plan_dir, goal)
    print(f"PLAN_KIT READY: {plan_dir / 'portrait.png'} ({meta['size'][0]}x{meta['size'][1]}) + instructions.txt", flush=True)

    result: dict[str, Any] = {"plan_dir": str(plan_dir), "source": meta}

    plan_path = plan_json or (plan_dir / "plan.json" if (plan_dir / "plan.json").exists() else None)
    if plan_path is not None:
        spec = json.loads(Path(plan_path).read_text(encoding="utf-8-sig"))
        jobs = build_crop_jobs(spec, plan_dir)
        result["jobs_count"] = len(jobs)
        result["requests"] = str(plan_dir / "requests.json")
        print(
            f"PLAN_CROPS PASS: {len(jobs)} zero-stretch ratio-padded crops -> {plan_dir / 'crops'} "
            f"(requests: {plan_dir / 'requests.json'})",
            flush=True,
        )

    if unpack:
        parts_out = Path(cfg["paths"]["parts_dir"]) if cfg.get("paths", {}).get("parts_dir") else (plan_dir / "unpacked_parts")
        unpacked = unpack_planned_parts(plan_dir, parts_out)
        result["unpacked"] = unpacked
        print(
            f"PLAN_UNPACK DONE: {unpacked['unpacked']} parts unpacked -> {parts_out} "
            f"(missing={len(unpacked['missing'])})",
            flush=True,
        )
        if unpacked["missing"]:
            print("  Missing returns in plan/parts/: " + ", ".join(unpacked["missing"][:8]), flush=True)

    return result
