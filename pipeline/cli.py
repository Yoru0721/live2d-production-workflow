"""Unified CLI for the Live2D -> VTube Studio Production Pipeline (LangCore-Studio-free).

Usage:
    python pipeline/cli.py <command> --config pipeline/configs/<char>.json [options]

Commands:
    plan-layers   [v1.5] Dynamic character-specific layer planning, zero-stretch crops & return unpacking
    detail-budget [v1.5] Close-up pixel sampling budget (2K/4K/8K) & direct single-pass high-res tile export
    verify-sheets Raw layer sheet gate (PNG signature, native alpha, zero fake checkerboard, Canvas Lock)
    fit-layers    [v1.5] Front-to-back integer alignment & safe 3x3 interior source RGB color restoration
    audit         Pre-rig asset audit (2K bounds, ear symmetry, neck height, 5x diff heatmap, hair Gate 2/2b)
    pack-psd      Pack layered RGBA PNGs (optional `--fit`) into a standard layered Adobe .psd (Single Source of Truth)
    rig-base      Import .psd into PSD2Live 3.8.2, apply semantic tags, generate & bake base rig (keeps native 9x5 head XY)
    polish        [v1.5] Commercial polish (multi-curtain hair gravity & 3.8.2 silky physics, blink/brow/bleed/VTS clamps)
    hair-silk     Apply C-infinity single-arc cubic Bezier hair turn, Z-drape, & silky ribbon physics
    attach-sync   Per-vertex barycentric surface sync for detached accessories (hairpins, clips)
    qa            Run 5-gate numerical QA (atlas bleed, core_check, toggle_check, hair waviness/flips, attach drift)
    render        Render self-contained Playwright + PixiJS Cubism 4 visual review stills
    release       Package CRC-verified .zip, apply safe VTS angle clamps, optional SHA-256 VTS install
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

PIPELINE_DIR = Path(__file__).resolve().parent
if str(PIPELINE_DIR) not in sys.path:
    sys.path.insert(0, str(PIPELINE_DIR))

from lib.config import load_config  # noqa: E402
from stages import (  # noqa: E402
    attach_sync,
    audit_assets,
    detail_budget,
    fit_layers,
    hair_silk,
    pack_psd,
    plan_layers,
    polish_rig,
    qa_suite,
    release_vts,
    render_review,
    rig_base,
    verify_sheets,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Live2D -> VTube Studio Reusable Production Pipeline")
    sub = parser.add_subparsers(dest="cmd", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--config", "-c", required=True, help="Path to character JSON config (e.g. pipeline/configs/shiro_v4.json)")

    p_plan = sub.add_parser("plan-layers", help="[v1.5] Dynamic layer planning, ratio-padded crops & unpacking")
    add_common(p_plan)
    p_plan.add_argument("--intent", help="Motion & detail intent for this character")
    p_plan.add_argument("--plan", help="Path to plan.json to validate and slice ratio-padded crops")
    p_plan.add_argument("--unpack", action="store_true", help="Unpad returned PNGs in plan/parts/ into parts_dir")
    p_plan.add_argument("--out-dir", help="Optional override plan workspace directory")

    p_db = sub.add_parser("detail-budget", help="[v1.5] Close-up pixel sampling budget (2K/4K/8K) & direct high-res tiles")
    add_common(p_db)
    p_db.add_argument("--plan-dir", help="Directory containing requests.json & parts/ (defaults to output_dir/plan)")
    p_db.add_argument("--long-edges", nargs="+", type=int, help="Target canvas long edges (e.g. 2048 4096 8192)")
    p_db.add_argument("--tiles", action="store_true", help="Resample raw close-ups directly into target tiles without downscaling")
    p_db.add_argument("--target-edge", type=int, default=4096, help="Target long edge for --tiles export (default 4096)")
    p_db.add_argument("--out-dir", help="Optional override output directory")

    p_vs = sub.add_parser("verify-sheets", help="Verify raw layer sheets via rigkit (PNG sig, native alpha, no checkerboard)")
    add_common(p_vs)
    p_vs.add_argument("--sheets-dir", help="Override raw sheets directory")
    p_vs.add_argument("--allow-chroma", action="store_true", help="Allow opaque #00FF00 chroma fallback sheets")

    p_fit = sub.add_parser("fit-layers", help="[v1.5] Align & restore visible RGB from master_front + 5x diff heatmaps")
    add_common(p_fit)
    p_fit.add_argument("--out-dir", help="Optional override output directory for fitted parts & reports")

    add_common(sub.add_parser("audit", help="Run pre-rig asset audit, 5x diff heatmap & hair/bow overlap X-ray"))

    p_psd = sub.add_parser("pack-psd", help="Pack layered RGBA PNGs into a standard layered .psd")
    add_common(p_psd)
    p_psd.add_argument("--out", help="Optional override output .psd path")
    p_psd.add_argument("--fit", action="store_true", help="[v1.5] Run front-to-back alignment & RGB color restoration before packing")
    p_psd.add_argument("--no-fit", action="store_true", help="Disable layer_fit even if enabled in config")

    add_common(sub.add_parser("rig-base", help="Import .psd into PSD2Live and build base auto-rig"))

    p_pol = sub.add_parser("polish", help="[v1.5] Commercial polish (native 3.8.2 XY + multi-curtain hair + VTS fixes)")
    add_common(p_pol)
    p_pol.add_argument("--project", help="Optional input .psd2live path")
    p_pol.add_argument("--hair-mode", choices=("v1.4", "v1.5"), help="[v1.5] Override hair dynamics mode")

    p_hair = sub.add_parser("hair-silk", help="Apply C-inf ripple-free hair turn, Z-drape & ribbon physics")
    add_common(p_hair)
    p_hair.add_argument("--project", help="Optional input .psd2live path")

    p_att = sub.add_parser("attach-sync", help="Per-vertex surface lock for detached accessories (hairpins/clips)")
    add_common(p_att)
    p_att.add_argument("--project", help="Optional input .psd2live path")

    p_qa = sub.add_parser("qa", help="Run 5-gate numerical QA on a VTS model directory")
    add_common(p_qa)
    p_qa.add_argument("--model-dir", help="Optional override VTS model directory")

    p_ren = sub.add_parser("render", help="Render Playwright Cubism 4 visual review stills")
    add_common(p_ren)
    p_ren.add_argument("--model-dir", help="Optional override candidate model directory")
    p_ren.add_argument("--single", action="store_true", help="Render only candidate model (skip baseline comparison)")

    p_rel = sub.add_parser("release", help="Package .zip, check diff-budget, and optionally sync to VTube Studio")
    add_common(p_rel)
    p_rel.add_argument("--model-dir", help="Optional override VTS model directory")
    p_rel.add_argument("--version", default="release", help="Version label for .zip name")
    p_rel.add_argument("--apply-clamps", action="store_true", help="Write safe VTS angle clamps to .vtube.json")
    p_rel.add_argument("--install", action="store_true", help="Sync with SHA-256 verification into VTube Studio Live2DModels")
    p_rel.add_argument("--allow-diff", nargs="*", help="Enforce diff-budget: only these relative files may differ from baseline")

    args = parser.parse_args(argv)
    cfg = load_config(args.config)

    if args.cmd == "plan-layers":
        plan_layers.run(
            cfg,
            intent=args.intent,
            plan_json=Path(args.plan) if args.plan else None,
            unpack=args.unpack,
            out_dir=Path(args.out_dir) if args.out_dir else None,
        )
    elif args.cmd == "detail-budget":
        detail_budget.run(
            cfg,
            plan_dir=Path(args.plan_dir) if args.plan_dir else None,
            long_edges=args.long_edges,
            emit_tiles_edge=args.target_edge if args.tiles else None,
            out_dir=Path(args.out_dir) if args.out_dir else None,
        )
    elif args.cmd == "verify-sheets":
        verify_sheets.run(cfg, Path(args.sheets_dir) if args.sheets_dir else None, require_native=not args.allow_chroma)
    elif args.cmd == "fit-layers":
        fit_layers.run(cfg, Path(args.out_dir) if args.out_dir else None)
    elif args.cmd == "audit":
        audit_assets.run(cfg)
    elif args.cmd == "pack-psd":
        apply_fit = True if args.fit else (False if args.no_fit else None)
        pack_psd.run(cfg, Path(args.out) if args.out else None, apply_fit=apply_fit)
    elif args.cmd == "rig-base":
        rig_base.run(cfg)
    elif args.cmd == "polish":
        polish_rig.run(
            cfg,
            Path(args.project) if args.project else None,
            hair_mode_override=args.hair_mode,
        )
    elif args.cmd == "hair-silk":
        hair_silk.run(cfg, Path(args.project) if args.project else None)
    elif args.cmd == "attach-sync":
        attach_sync.run(cfg, Path(args.project) if args.project else None)
    elif args.cmd == "qa":
        qa_suite.run(cfg, Path(args.model_dir) if args.model_dir else None)
    elif args.cmd == "render":
        if args.single or args.model_dir:
            mdir = Path(args.model_dir or cfg["paths"]["model_dir"])
            panels = [(cfg.get("model_label", cfg["character_id"]), mdir)]
            if not args.single and cfg["paths"].get("baseline_model_dir"):
                panels.insert(0, (cfg.get("baseline_label", "Baseline"), Path(cfg["paths"]["baseline_model_dir"])))
            render_review.run(cfg, panels)
        else:
            render_review.run(cfg)
    elif args.cmd == "release":
        release_vts.run(
            cfg,
            model_dir=Path(args.model_dir) if args.model_dir else None,
            install_vts=args.install,
            apply_clamps=args.apply_clamps,
            allowed_diff=args.allow_diff,
            version_label=args.version,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
