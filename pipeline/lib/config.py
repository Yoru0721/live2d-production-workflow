"""Config loader, path resolution, SHA-256 helpers, and diff-budget enforcement."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

PIPELINE_ROOT = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = PIPELINE_ROOT.parent


def read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path: Path, obj: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def dir_checksums(root: Path, exclude: tuple[str, ...] = ("items_pinned_to_model.json",)) -> dict[str, str]:
    root = Path(root)
    return {
        p.relative_to(root).as_posix(): sha256_file(p)
        for p in sorted(root.rglob("*"))
        if p.is_file() and p.name not in exclude
    }


def check_diff_budget(old_sums: dict[str, str], new_sums: dict[str, str], allowed: list[str] | None) -> list[str]:
    """Return list of changed/added/removed relative paths; raise AssertionError if any violate allowed budget."""
    keys = sorted(set(old_sums) | set(new_sums))
    changed = [k for k in keys if old_sums.get(k) != new_sums.get(k)]
    if allowed is not None:
        allowed_set = set(allowed)
        unexpected = [k for k in changed if k not in allowed_set]
        if unexpected:
            raise AssertionError(
                f"Diff-budget violation! Unexpected changed files: {unexpected} (allowed: {sorted(allowed_set)})"
            )
    return changed


def resolve_path(raw: str | None, base: Path) -> Path | None:
    if not raw:
        return None
    p = Path(raw)
    return p if p.is_absolute() else (base / p).resolve()


def load_config(config_path: str | Path) -> dict[str, Any]:
    cfg_file = Path(config_path).resolve()
    cfg = read_json(cfg_file)
    cfg["_config_path"] = str(cfg_file)
    cfg["_config_dir"] = str(cfg_file.parent)
    base = WORKSPACE_ROOT

    # Normalize commonly used paths
    paths = cfg.setdefault("paths", {})
    for key in (
        "tools_root",
        "vts_kit_lib",
        "vts_models_dir",
        "master_front",
        "parts_dir",
        "psd_path",
        "project_path",
        "model_dir",
        "baseline_model_dir",
        "output_dir",
        "toggle_checks",
    ):
        if key in paths and paths[key]:
            paths[key] = str(resolve_path(paths[key], base))
    return cfg
