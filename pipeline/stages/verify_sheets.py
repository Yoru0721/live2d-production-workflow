"""Stage 1b Gate: Verify raw Nano Banana 3 layer sheets using rigkit (pipeline-v1.2).

Checks every raw generated sheet BEFORE part extraction:
  1. True lossless PNG signature (rejects JPEG masquerading as .png)
  2. Native alpha channel present (`has_native_alpha`: exterior alpha == 0)
  3. Zero painted checkerboard grid (`detect_fake_checkerboard == False`)
  4. Canvas-lock size & alignment against `master_front.png`
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from lib.config import write_json
from lib.rigkit import load_required_png, verify_raw_sheet


def run(cfg: dict[str, Any], sheets_dir: Path | None = None, require_native: bool = True) -> dict[str, Any]:
    out_dir = Path(cfg["paths"]["output_dir"]) / "verify_sheets"
    out_dir.mkdir(parents=True, exist_ok=True)

    target_dir = sheets_dir or Path(cfg["paths"].get("raw_sheets_dir", ""))
    if not target_dir or not target_dir.exists():
        raise FileNotFoundError(f"Raw sheets directory not found: {target_dir}")

    canvas = cfg.get("canvas", {"width": 1728, "height": 2304})
    expected = (int(canvas["width"]), int(canvas["height"]))

    master_arr = None
    mf = cfg["paths"].get("master_front")
    if mf and Path(mf).exists():
        try:
            master_arr = load_required_png(mf, expected_size=expected, allow_aspect_rescale=True)
        except Exception:
            master_arr = None

    pngs = sorted(p for p in target_dir.iterdir() if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"))
    results = []
    failed = 0
    for p in pngs:
        r = verify_raw_sheet(
            p,
            expected_size=expected,
            master_arr=master_arr,
            require_native_alpha=require_native,
            allow_aspect_rescale=True,
        )
        results.append(r)
        if not r["pass"]:
            failed += 1
        tag = "PASS" if r["pass"] else "FAIL"
        extra = f"alpha0={r.get('zero_alpha_pct', 0):.1f}%"
        if "master_overlap_pct" in r:
            extra += f" overlap={r['master_overlap_pct']:.1f}%"
        print(f"  [{tag}] {p.name:28s} {extra} {'; '.join(r['errors'])}", flush=True)

    summary = {"sheets_dir": str(target_dir), "total": len(results), "failed": failed, "ok": failed == 0, "sheets": results}
    write_json(out_dir / "verify_sheets.json", summary)
    print(f"VERIFY_SHEETS: {len(results) - failed}/{len(results)} PASS -> {out_dir / 'verify_sheets.json'}", flush=True)
    if failed:
        raise RuntimeError(f"verify-sheets failed on {failed} sheet(s)! Regenerate failing sheets before extraction.")
    return summary
