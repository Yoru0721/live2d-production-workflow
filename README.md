# live2d-production-workflow (`v1.5`)

Reusable end-to-end **Agent Skill + CLI Pipeline** for turning anime character concept art into a commercial-grade **VTube Studio Cubism 4 (`.moc3`)** Live2D model — without LangCore Studio, using a standard 2K layered `.psd` as the decoupling boundary and preserving **PSD2Live 3.8.2's native 9×5 head XY rig**.

> Demo / reference configuration: **`Shiro-v4`** (formerly `yoru-chann` reference workflow) in [`pipeline/configs/shiro_v4.json`](./pipeline/configs/shiro_v4.json). No character images, `.psd`, or compiled `.moc3` binary assets are included in this repository.

## What's Included

- **Agent Skill (`v1.5`)**
  - [`.agents/skills/live2d-production-workflow/SKILL.md`](./.agents/skills/live2d-production-workflow/SKILL.md) — 6-stage SOP & Top Pitfalls quick-check
  - [`.agents/skills/live2d-production-workflow/references/layer-and-prompt-spec.md`](./.agents/skills/live2d-production-workflow/references/layer-and-prompt-spec.md) — Commercial draw-order stack, Canvas Lock & native transparent RGBA prompt blocks
  - [`.agents/skills/live2d-production-workflow/references/psd2live-playbook.md`](./.agents/skills/live2d-production-workflow/references/psd2live-playbook.md) — PSD2Live 3.8.2 rigging API traps, multi-curtain silky physics calibration, VTS clamps & QA checklist
- **Reusable Pipeline CLI**
  - [`pipeline/cli.py`](./pipeline/cli.py) & [`pipeline/README.md`](./pipeline/README.md)
  - [`pipeline/lib/`](./pipeline/lib/) — `layer_planner`, `detail_sampling`, `layer_fit`, `eye_extract`, `hair_v15`, `psd_writer`, `rigkit`, `p2l_bridge`, `attach_sync_keys.mjs`, `deep_qa.mjs`
  - [`pipeline/stages/`](./pipeline/stages/) — `plan_layers`, `detail_budget`, `verify_sheets`, `fit_layers`, `audit_assets`, `pack_psd`, `rig_base`, `polish_rig`, `qa_suite`, `render_review`, `release_vts`, `attach_sync`, `hair_silk`, `verify_hair_split`
  - [`pipeline/configs/_template.json`](./pipeline/configs/_template.json) — Starting template for new characters
  - [`pipeline/configs/shiro_v4.json`](./pipeline/configs/shiro_v4.json) — Validated 46-layer demo configuration (`Shiro-v4`)
- **Workspace Rules**
  - [`AGENTS.md`](./AGENTS.md)

## Quick Start (Windows PowerShell 5.1)

Update the local tool paths (`tools_root`, `vts_kit_lib`, `vts_models_dir`) in your character config copy of `pipeline/configs/_template.json`, then run:

```powershell
$py = 'C:\Users\<user>\.langcore-vts-kit\venv\Scripts\python.exe'

# 0) [Optional] Dynamic layer planning & close-up pixel budgeting
& $py pipeline/cli.py plan-layers   -c pipeline/configs/<char>.json --intent "Half-body streaming rig with multi-curtain layered hair"
& $py pipeline/cli.py plan-layers   -c pipeline/configs/<char>.json --plan <plan.json>
& $py pipeline/cli.py detail-budget -c pipeline/configs/<char>.json --long-edges 2048 4096 8192 --tiles --target-edge 4096

# 1) Verify raw native-RGBA sheets + source RGB restoration + pre-rig audit
& $py pipeline/cli.py verify-sheets -c pipeline/configs/<char>.json
& $py pipeline/cli.py fit-layers    -c pipeline/configs/<char>.json
& $py pipeline/cli.py audit         -c pipeline/configs/<char>.json

# 2) Pack layered PSD -> STOP and review all_parts_atlas.png + diff_5x_after.jpg before rigging
& $py pipeline/cli.py pack-psd      -c pipeline/configs/<char>.json --fit

# 3) Rig with PSD2Live 3.8.2 native 9x5 head XY + v1.5 commercial polish
& $py pipeline/cli.py rig-base      -c pipeline/configs/<char>.json
& $py pipeline/cli.py polish        -c pipeline/configs/<char>.json --hair-mode v1.5

# 4) Automated QA gates + Cubism 4 multi-angle renders
& $py pipeline/cli.py qa            -c pipeline/configs/<char>.json
& $py pipeline/cli.py render        -c pipeline/configs/<char>.json --single

# 5) Apply safe VTS clamps, package zip, and SHA-256 install to an isolated VTS slot
& $py pipeline/cli.py release       -c pipeline/configs/<char>.json --version v1.0 --apply-clamps --install
```

## License / Notes

- Requires a local installation of **PSD2Live 3.8.2** and **Cubism Core** (`vts-kit`) to compile `.moc3` models.
- Generator-agnostic: supports Nano Banana 3, Astra / GPT Image, or hand-painted transparent RGBA layers.
