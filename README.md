# live2d-production-workflow (`v1.5`)

> **Branch**: `public-release` — cleaned, portable, path-free public edition.

An end-to-end **Agent Skill + Python CLI Pipeline** for turning anime character concept art into a commercial-grade **VTube Studio Cubism 4 (`.moc3`)** Live2D model — using a standard 2K layered `.psd` as the decoupling boundary between art production and rigging, and preserving **PSD2Live 3.8.2's native 9×5 head XY rig**.

> Demo / reference configuration: **`Shiro-v4`** ([`pipeline/configs/shiro_v4.json`](./pipeline/configs/shiro_v4.json)). No character images, `.psd`, or compiled `.moc3` binary assets are included in this repository.

---

## Features

- **Standardized 6-Stage Workflow** (from concept art to VTube Studio `.moc3` package)
- **Dynamic Layer Planning (`plan-layers`)** — character-specific layer planning, zero-stretch ratio-padded close-up crops, and coordinate unpacking
- **Close-Up Detail Budgeting (`detail-budget`)** — 2K/4K/8K per-part pixel sampling margins and direct single-pass high-res assembly
- **Source RGB Restoration (`fit-layers`)** — front-to-back integer alignment + 3×3 interior-safe source RGB restoration with 5× Inferno difference heatmaps
- **Automated Pre-Rig Audit (`audit`)** — 5× rest-composite diff heatmap, Gate 2 blunt cut-edge check, Gate 2b duplicate hair IoU check, and full numbered atlas (`all_parts_atlas.png`)
- **One-Command Rig Polish (`polish --hair-mode v1.5`)** — keeps PSD2Live 3.8.2 native 9×5 head XY, adds multi-curtain `Z × BodyZ` hair gravity, 3.8.2-calibrated silky physics, single-brow cleanup, lower-eyelid blink fix, 3-pass union-grid hairpin sync, and 8 px solid-border atlas bleed
- **Automated QA & Safe Packaging (`qa`, `render`, `release`)** — Cubism Core numerical checks, Playwright multi-angle renders, safe VTS clamps, SHA-256 verification, and CRC-checked `.zip` packaging
- **Generator-Agnostic** — works with Nano Banana 3, Astra / GPT Image, or hand-painted transparent RGBA layers

---

## Project Structure

```text
.
├── .agents/skills/live2d-production-workflow/
│   ├── SKILL.md                             # 6-stage SOP & Top Pitfalls quick-check
│   └── references/
│       ├── layer-and-prompt-spec.md         # Draw-order stack & native-RGBA prompt blocks
│       └── psd2live-playbook.md             # PSD2Live 3.8.2 rigging traps, physics & VTS clamps
├── pipeline/
│   ├── cli.py                               # Unified Python CLI entry point
│   ├── README.md                            # Pipeline stage summary
│   ├── configs/
│   │   ├── _template.json                   # Portable starter config for new characters
│   │   └── shiro_v4.json                    # Validated 46-layer demo config (Shiro-v4)
│   ├── lib/                                 # Core helpers (config, eye_extract, hair_v15, layer_fit, etc.)
│   └── stages/                              # Individual pipeline stages
├── AGENTS.md                                # Agent workspace rules & hard constraints
├── requirements.txt                         # Python dependencies
└── README.md
```

---

## Prerequisites & Dependencies

### 1. Python Environment (3.10+)

Install the Python dependencies listed in [`requirements.txt`](./requirements.txt):

```bash
python -m pip install -r requirements.txt

# Optional: only required for `render` (Cubism 4 headless WebGL screenshots)
python -m playwright install chromium
```

### 2. Node.js (18+)

The helper scripts (`pipeline/lib/attach_sync_keys.mjs`, `pipeline/lib/deep_qa.mjs`) use only Node.js built-in modules (`node:fs`, `node:url`) — **no `npm install` required**.

### 3. External Tools (Configured via Environment Variables or Config JSON)

This repository does **not** bundle proprietary or third-party binaries. Provide the paths to your own local installations using either environment variables or `paths` in your character JSON config:

| Environment Variable | Config Field (`paths.*`) | Description |
| :--- | :--- | :--- |
| `PSD2LIVE_TOOLS_ROOT` | `tools_root` | Directory containing headless **PSD2Live 3.8.2** tools and `vendor/live2dcubismcore.min.js` |
| `VTS_KIT_LIB` | `vts_kit_lib` | Directory containing your `vts-kit/lib` Python bridge modules |
| `VTS_MODELS_DIR` | `vts_models_dir` | **VTube Studio** `StreamingAssets/Live2DModels` directory (only needed for `release --install`) |

Example (cross-platform Python snippet to verify your environment before running):

```python
import os

os.environ["PSD2LIVE_TOOLS_ROOT"] = "/path/to/psd2live/tools"
os.environ["VTS_KIT_LIB"] = "/path/to/vts-kit/lib"
os.environ["VTS_MODELS_DIR"] = "/path/to/VTube Studio/StreamingAssets/Live2DModels"
```

---

## Usage (Cross-Platform Python CLI)

1. Copy [`pipeline/configs/_template.json`](./pipeline/configs/_template.json) to `pipeline/configs/<char>.json`.
2. Fill in your character's canvas size, layer paths, bounds, tags, and `paths.*` (or set the environment variables above).
3. Run the stages step by step using Python:

```bash
# 0) [Optional] Dynamic layer planning & close-up detail pixel budgeting
python pipeline/cli.py plan-layers   -c pipeline/configs/<char>.json --intent "Half-body streaming rig with multi-curtain layered hair"
python pipeline/cli.py plan-layers   -c pipeline/configs/<char>.json --plan <plan.json>
python pipeline/cli.py detail-budget -c pipeline/configs/<char>.json --long-edges 2048 4096 8192 --tiles --target-edge 4096

# 1) Verify raw native-RGBA sheets + source RGB restoration + pre-rig audit
python pipeline/cli.py verify-sheets -c pipeline/configs/<char>.json
python pipeline/cli.py fit-layers    -c pipeline/configs/<char>.json
python pipeline/cli.py audit         -c pipeline/configs/<char>.json

# 2) Pack layered PSD -> STOP and inspect audit/all_parts_atlas.png & layer_fit/diff_5x_after.jpg before rigging
python pipeline/cli.py pack-psd      -c pipeline/configs/<char>.json --fit

# 3) Auto-rig (keeps PSD2Live 3.8.2 native 9x5 head XY) + v1.5 commercial polish
python pipeline/cli.py rig-base      -c pipeline/configs/<char>.json
python pipeline/cli.py polish        -c pipeline/configs/<char>.json --hair-mode v1.5

# 4) Automated numerical QA gates + Cubism 4 multi-angle renders
python pipeline/cli.py qa            -c pipeline/configs/<char>.json
python pipeline/cli.py render        -c pipeline/configs/<char>.json --single

# 5) Apply safe VTS clamps, build zip archive, and SHA-256 install into an isolated VTS slot
python pipeline/cli.py release       -c pipeline/configs/<char>.json --version v1.0 --apply-clamps --install
```

### Mandatory Manual Sign-Off Gates
1. **Before `rig-base`**: visually inspect `audit/all_parts_atlas.png`, `layer_fit/diff_5x_after.jpg`, and the packed `.psd`.
2. **Before `release --install`**: inspect the multi-angle renders from `render` (yaw ±28°, pitch ±20°, diagonals, Z ±20° back hair, blink states `0.06 / 0.45 / 0.0`, brow angle, mouth open) and verify live tracking in VTube Studio.

---

## Referenced Open-Source Projects & Credits

This workflow builds on and takes inspiration from the following open-source projects, SDKs, and tools:

- **PSD2Live** (`psd2live-3.8.2`) — Headless PSD-to-Live2D auto-rigging & Cubism 4 compilation toolchain used for Stage 3 (`rig-base` / `polish`).
- **Live2D Cubism SDK / Cubism Core** (`live2dcubismcore.min.js`) — Official Live2D runtime core used for `.moc3` evaluation, QA verification, and headless WebGL rendering.
- **VTube Studio** — Target Cubism 4 live face-tracking host app (`*.vtube.json` parameter clamps, hotkey normalization, and live QA).
- **Playwright** (Microsoft) — Headless Chromium automation for Cubism 4 multi-angle visual QA renders (`pipeline/stages/render_review.py`).
- **Pillow** & **NumPy** — Pure-Python RGBA image processing, alpha/edge verification, color bleed, source RGB restoration, and PSD generation.
- **LangCore / `vts-kit` concepts** — Early bridge conventions and adaptive eye-layer decomposition concepts (this workflow is designed to run independently without LangCore Studio).

All trademarks, SDKs, and referenced software belong to their respective authors and organizations. Please comply with each project's own license when installing external dependencies (such as the Live2D Cubism Core license).

---

## Security & Desensitization

- Contains **no API keys, tokens, credentials, personal emails, or local machine paths**.
- Contains **no proprietary model binaries (`.moc3`, `.psd2live`) or character art assets**.
