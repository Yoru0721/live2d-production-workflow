"""Stage 5: VTube Studio safe clamping, diff-budget check, SHA-256 sync, & CRC .zip release."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
from typing import Any
import zipfile

from lib.config import check_diff_budget, dir_checksums, read_json, sha256_file, write_json

DEFAULT_SAFE_CLAMPS = {
    "ParamAngleX": {"InputRangeLower": -30.0, "InputRangeUpper": 30.0, "OutputRangeLower": -30.0, "OutputRangeUpper": 30.0, "ClampOutput": True},
    "ParamAngleY": {"InputRangeLower": -30.0, "InputRangeUpper": 30.0, "OutputRangeLower": -22.0, "OutputRangeUpper": 20.0, "ClampOutput": True},
    "ParamAngleZ": {"InputRangeLower": -30.0, "InputRangeUpper": 30.0, "OutputRangeLower": -20.0, "OutputRangeUpper": 20.0, "ClampOutput": True},
    "ParamBodyAngleX": {"InputRangeLower": -30.0, "InputRangeUpper": 30.0, "OutputRangeLower": -8.0, "OutputRangeUpper": 8.0, "ClampOutput": True},
    "ParamBodyAngleY": {"InputRangeLower": -30.0, "InputRangeUpper": 30.0, "OutputRangeLower": -8.0, "OutputRangeUpper": 8.0, "ClampOutput": True},
    "ParamBodyAngleZ": {"InputRangeLower": -30.0, "InputRangeUpper": 30.0, "OutputRangeLower": -8.0, "OutputRangeUpper": 8.0, "ClampOutput": True},
    "ParamEyeLOpen": {"InputRangeLower": 0.18, "InputRangeUpper": 0.85, "OutputRangeLower": 0.0, "OutputRangeUpper": 1.0, "ClampOutput": True},
    "ParamEyeROpen": {"InputRangeLower": 0.18, "InputRangeUpper": 0.85, "OutputRangeLower": 0.0, "OutputRangeUpper": 1.0, "ClampOutput": True},
    "ParamMouthOpenY": {"InputRangeLower": 0.08, "InputRangeUpper": 0.75, "OutputRangeLower": 0.0, "OutputRangeUpper": 1.0, "ClampOutput": True},
}


def apply_vts_safe_clamps(vtube_json: Path, clamps: dict[str, dict[str, Any]] | None = None) -> int:
    """Enforce safe VTS angle clamps and fix PSD2Live's invalid ScreenButton=0 bug."""
    data = read_json(vtube_json)
    rules = {**DEFAULT_SAFE_CLAMPS, **(clamps or {})}
    updated = 0
    for ps in data.get("ParameterSettings", []):
        out_id = ps.get("OutputLive2D")
        if out_id in rules:
            for k, v in rules[out_id].items():
                ps[k] = v
            updated += 1
    for hk in data.get("Hotkeys", []):
        trig = hk.get("Triggers")
        if isinstance(trig, dict) and trig.get("ScreenButton") == 0:
            trig["ScreenButton"] = -1
    write_json(vtube_json, data)
    return updated


def is_vts_running() -> bool:
    try:
        out = subprocess.check_output(["tasklist", "/FI", "IMAGENAME eq VTube Studio.exe"], encoding="utf-8", errors="ignore")
        return "VTube Studio.exe" in out
    except Exception:
        return False


def run(
    cfg: dict[str, Any],
    model_dir: Path | None = None,
    install_vts: bool = False,
    apply_clamps: bool = False,
    allowed_diff: list[str] | None = None,
    version_label: str = "release",
) -> dict[str, Any]:
    src = (model_dir or Path(cfg["paths"]["model_dir"])).resolve()
    out_dir = Path(cfg["paths"]["output_dir"]) / "release"
    out_dir.mkdir(parents=True, exist_ok=True)
    vts_name = cfg.get("vts_model_name", cfg["character_id"])

    if apply_clamps:
        vtube_files = list(src.glob("*.vtube.json"))
        for vf in vtube_files:
            n = apply_vts_safe_clamps(vf, cfg.get("vts_safe_clamps"))
            print(f"RELEASE: applied {n} safe clamps & ScreenButton normalization to {vf.name}", flush=True)

    # Compute checksums & optional diff-budget check against baseline
    new_sums = dir_checksums(src)
    changed = []
    base_dir = cfg["paths"].get("baseline_model_dir")
    if allowed_diff is not None and base_dir and Path(base_dir).exists():
        old_sums = dir_checksums(Path(base_dir))
        changed = check_diff_budget(old_sums, new_sums, allowed_diff)
        print(f"DIFF_BUDGET PASS: changed={changed}", flush=True)

    write_json(out_dir / "checksums.json", new_sums)

    # Package CRC-verified zip
    zip_path = out_dir / f"{vts_name}-{version_label}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for rel in sorted(new_sums):
            z.write(src / rel, f"{vts_name}/{rel}")
    with zipfile.ZipFile(zip_path, "r") as z:
        bad = z.testzip()
        assert bad is None, f"Corrupt ZIP entry: {bad}"
    print(f"PACKAGED: {zip_path} ({zip_path.stat().st_size / 1e6:.2f} MB, {len(new_sums)} files, CRC OK)", flush=True)

    synced_to = None
    vts_running = is_vts_running()
    if install_vts:
        vts_root = Path(cfg["paths"]["vts_models_dir"]).resolve()
        dst = vts_root / vts_name
        dst.mkdir(parents=True, exist_ok=True)
        for rel, expected_sha in new_sums.items():
            target = dst / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src / rel, target)
            actual = sha256_file(target)
            if actual != expected_sha:
                raise RuntimeError(f"SHA-256 mismatch on synced file: {rel}")
        synced_to = str(dst)
        print(f"SYNC_VTS PASS: {len(new_sums)}/{len(new_sums)} files SHA-256 verified -> {dst}", flush=True)
        if vts_running:
            print(
                "[IMPORTANT] VTube Studio.exe is currently running! Switch to another model and back "
                f"to '{vts_name}' to reload — do NOT close VTS directly or it may overwrite .vtube.json.",
                flush=True,
            )

    return {"zip": str(zip_path), "files": len(new_sums), "changed": changed, "synced_to": synced_to, "vts_running": vts_running}
