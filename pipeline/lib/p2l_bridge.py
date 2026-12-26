"""Bridge to local PSD2Live, vts-kit/lib, Cubism Core JS, and Node.js."""
from __future__ import annotations

import os
from pathlib import Path
import sys
from typing import Any


def setup_vts_kit(cfg: dict[str, Any]) -> tuple[Path, Path]:
    """Configure VTS_KIT_TOOLS & sys.path for vts-kit/lib; returns (vts_kit_lib, tools_root)."""
    paths = cfg.get("paths", {})
    tools_root = Path(paths["tools_root"]).resolve()
    vts_kit_lib = Path(paths["vts_kit_lib"]).resolve()
    os.environ["VTS_KIT_TOOLS"] = str(tools_root)
    if str(vts_kit_lib) not in sys.path:
        sys.path.insert(0, str(vts_kit_lib))
    return vts_kit_lib, tools_root


def vendor_dir(cfg: dict[str, Any]) -> Path:
    return Path(cfg["paths"]["tools_root"]).resolve() / "vendor"


def core_js_path(cfg: dict[str, Any]) -> Path:
    p = vendor_dir(cfg) / "live2dcubismcore.min.js"
    if not p.exists():
        raise FileNotFoundError(f"Cubism Core JS missing: {p}")
    return p
