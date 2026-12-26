---
name: live2d-production-workflow
description: >-
  End-to-end reusable production workflow (`v1.5`) for turning anime character concept art
  into a commercial-grade VTube Studio Cubism 4 Live2D model (without LangCore Studio),
  keeping PSD2Live 3.8.2's native 9x5 head XY rig while adding dynamic character-specific
  layer planning (`plan-layers`), close-up detail pixel budgeting & direct high-res assembly
  (`detail-budget`), front-to-back source RGB color restoration (`fit-layers`) + 5x diff heatmap,
  multi-curtain hair gravity & 3.8.2-calibrated silky physics (`polish --hair-mode v1.5`),
  Cubism Core / Playwright QA, and safe VTS packaging. Generator-agnostic (NB3 / Astra / hand-drawn).
  Use when creating a new Live2D character, planning dynamic layers, painting close-up details,
  packing a layered PSD, rigging hair/eyes/accessories in PSD2Live, running Live2D QA,
  or releasing models to VTube Studio.
---

# Live2D -> VTube Studio Production Workflow (`v1.5`)

> **CRITICAL TOOLING FACT**: This machine has headless **`psd2live-3.8.2`** (`D:\playground\live2D test\Yoru-Live2D\tools`) + `vts-kit` + `pipeline/cli.py`, which compiles official **Cubism 4 `.moc3`** models directly from a layered `.psd`. **NEVER** claim `.moc3` requires desktop Cubism Editor, and **NEVER** propose or fall back to an HTML/Canvas 2.5D web avatar.

Standardized 6-stage pipeline distilled from **`Shiro-v4.3.2` (`shiro-v4.3.1-blink-clean`, formerly `yoru-chann` reference workflow)** and commercial reference dissection (**`DeepSeek-chan` / 大肥鱼**). Completely skips LangCore Studio; uses a **standard 2K layered `.psd` (`1728x2304` or `1728x3072`)** as the decoupling boundary between art production and Live2D rigging.

- **Pipeline CLI**: [pipeline/cli.py](../../../pipeline/cli.py)
- **Character Config Template (v1.5 dynamic split + `layer_fit` + multi-curtain `hair_mode: v1.5`, native 3.8.2 XY)**: [pipeline/configs/_template.json](../../../pipeline/configs/_template.json)
- **Validated Reference Config**: [pipeline/configs/shiro_v4.json](../../../pipeline/configs/shiro_v4.json) (5-layer commercial hair + `polish`, demo character `Shiro-v4`)
- **Layer & Prompt Spec (`v1.5`)**: [references/layer-and-prompt-spec.md](./references/layer-and-prompt-spec.md)
- **PSD2Live Rigging, Pitfall Catalog & QA Playbook (`v1.5`)**: [references/psd2live-playbook.md](./references/psd2live-playbook.md)

---

## 6-Stage End-to-End SOP

### Stage 0 — Front Master (`master_front.png`)
1. Establish a single symmetric neutral standing illustration at **2K (`1728x2304` half-body or `1728x3072` knee-length)**. Avoid blind 4K upscaling (causes distant aliasing & moire in VTS).
2. Keep `master_front.png` read-only as the ground-truth reference for perspective, collar folds, ear symmetry, and color harmony.

### Stage 1 — Dynamic Layer Planning (`plan-layers`), Close-Up Detail Painting (`detail-budget`), & Native-RGBA Layer Split
Read [references/layer-and-prompt-spec.md](./references/layer-and-prompt-spec.md) before generating or splitting layers.
- **Generator-Agnostic Policy (`v1.5`)**: Do **NOT** hard-lock a single image generator. You may use **Nano Banana 3**, **Astra / GPT Image** (especially with local close-up crops + `fit-layers` color restoration), or hand-painting — let `verify-sheets`, `fit-layers` 5× diff heatmaps, and human art review decide what looks best for each character!
- **`[v1.5]` Dynamic Character-Specific Layer Planning (`plan-layers`)**:
  - Instead of forcing a fixed inventory on every character, run `pipeline/cli.py plan-layers -c <cfg> --intent "<motion brief>"` to generate `portrait.png` + `instructions.txt`.
  - After crafting/approving `plan.json` (with custom multi-curtain hair `back_strand_L/R`, `twintail_L/R`, `ahoge`, braids, scarves, or tight close-up `box` crops), run `plan-layers --plan plan.json` to emit zero-stretch ratio-padded crops (`crops/`) + `requests.json`, and `--unpack` to map returned transparent PNGs back to canvas coordinates!
- **`[v1.5]` Local Close-Up Pixel Budgeting & Direct High-Res Assembly (`detail-budget`)**:
  - For full-body / knee-length characters that also zoom in for half-body streaming, paint eyes/face/bangs/collar on high-res local close-up crops from `plan-layers`, run `pipeline/cli.py detail-budget -c <cfg> --long-edges 2048 4096 8192` to verify per-part sampling margins (`>= 1.0`), and use `--tiles --target-edge 4096|8192` to resample ONCE directly onto the target canvas without losing brushwork through a low-res intermediate canvas!
- **Mandatory `rigkit` Raw-Sheet Gate** before part extraction:
  ```powershell
  & 'C:\Users\Yoru\.langcore-vts-kit\venv\Scripts\python.exe' pipeline/cli.py verify-sheets --config pipeline/configs/<char>.json
  ```
  Verifies true PNG signature (no JPEG), `has_native_alpha == True`, `detect_fake_checkerboard == False`, and Canvas-Lock alignment against `master_front.png`. Regenerate or refine any failing sheet.
- **Commercial Multi-Layer Zero-Duplicate Depth Hair (`v1.5` Multi-Curtain Standard)**:
  1. `back_hair` (`z=10`, `["hair","back"]`) — central rear silhouette behind neck/torso.
  2. `back_strand_R / L` (`z=12/13`, `["hair","back"]`, optional) & `twintail_R / L` (`z=16/18`, `["hair","back"]`, optional) — distinct multi-curtain inner/outer rear locks when the hairstyle has long layered drapes or twin-tails (each gets independent gravity & 3.8.2 silky physics!).
  3. `hair_crown_back` (`z=38`, `["hair","back"]`) — head-level upper skull dome derived cleanly from `back_hair`.
  4. `hair_shadow_face` (`z=375`, `["face","detail"]`) — deterministic soft bangs shadow faded smoothly to `0` above lower cheek/jaw (`normal` blend for 100% Cubism/VTS parity).
  5. `hair_bangs_center` (`z=412`), `hair_bangs_side_R / L` (`z=425/428`), `hair_side_R / L` (`z=435/438`), optional `ahoge` (`z=442`) — complete tapered dark outlines on all edges, zero blunt scissor cuts (`audit` Gate 2) and zero duplicate ribbons (`IoU <= 35%`, Gate 2b).
- **Hand-Drawn Eye & Upper-Body Trio Rules (MANDATORY)**:
  1. **Use `pipeline/lib/eye_extract.py`**: preserves the artist's ACTUAL hand-drawn upper lashes, tapered wing tips, and iris gradient with harmonic highlight inpainting. **NEVER** use raw `diff_layer` polygon slicing and **NEVER** replace eyes with flat vector arcs.
  2. **Upper-body trio (`jacket_torso`, `arm_R/L`, `body_inner`)**: always generate 3 isolated Native-RGBA sheets — unbroken full collar tips on `jacket_torso`, rounded shoulder caps with zero hem scraps on `arm_R/L`, tall neck (`+30 px` above chin) with `collar_back` strictly behind `body_inner` (`35 < 40`).
  3. **Symmetric ears & detached accessories**: `ear_R/L` tucked `>= 12 px` behind `face_base` within `<= 2 px` symmetry; `hairpin_*` & `bow_head_*` on their own sheets (`draw_order >= 475`).

### Stage 2 — Visual Fidelity Restoration (`fit-layers`), Asset Audit, `.psd` Packaging, & **MANDATORY Human Approval Gate**
1. Copy `pipeline/configs/_template.json` to `pipeline/configs/<char>.json` and populate layer paths, bounds, tags (use real PSD2Live list tags like `["hair", "front"]`, **NEVER** dotted strings like `"hair.front"`!), `layer_fit`, and `polish` (`head_mode`, `hair_mode`, `accessory_binds`, optional multi-curtain `back_strand_L/R` / `twintail_L/R` / `ahoge` / custom `strands`).
2. Run **`v1.5` visual fidelity restoration** (front-to-back integer alignment + safe 3×3 interior RGB color restoration from `master_front.png`, preserving edge AA, alpha, and occluded underpaint) and pre-rig asset audit (now includes **5× rest-composite difference heatmap + per-layer visible MAE ranking**, **Gate 2 blunt unstroked cut-edge scan**, **Gate 2b cross-layer duplicate hair IoU > 35% detector**, ear symmetry, neck height, chroma-green scan, eye lash contamination, **`audit/all_parts_atlas.png`**, and `audit/parts_closeup_sheet.png`):
   ```powershell
   & 'C:\Users\Yoru\.langcore-vts-kit\venv\Scripts\python.exe' pipeline/cli.py fit-layers --config pipeline/configs/<char>.json
   & 'C:\Users\Yoru\.langcore-vts-kit\venv\Scripts\python.exe' pipeline/cli.py audit      --config pipeline/configs/<char>.json
   ```
3. Inspect **`layer_fit/diff_5x_before.jpg`**, **`layer_fit/diff_5x_after.jpg`**, **`audit/all_parts_atlas.png`**, and **`audit/parts_closeup_sheet.png`** yourself first with `read_file` and fix EVERY warning before packing `.psd`.
4. Pack verified PNG layers into the canonical layered `.psd` (add `--fit` to pack the color-restored layers non-destructively):
   ```powershell
   & 'C:\Users\Yoru\.langcore-vts-kit\venv\Scripts\python.exe' pipeline/cli.py pack-psd --config pipeline/configs/<char>.json --fit
   ```
5. **STOP — MANDATORY Human Art Sign-Off BEFORE Stage 3 Rigging**:
   - Present clickable links to **`audit/all_parts_atlas.png`**, **`layer_fit/diff_5x_after.jpg`**, and **`<char>.psd`** to the user.
   - **Do NOT proceed to `rig-base` until the user approves the PSD and all parts!** If the user flags `#NN` / layer name, fix only that part, re-run `fit-layers` + `audit` + `pack-psd --fit`, and confirm.

### Stage 3 — PSD2Live 3.8.2 Base Rig (Native 9×5 Head XY) + One-Command Commercial Polish (`v1.5`)
Read [references/psd2live-playbook.md](./references/psd2live-playbook.md) before modifying deformers.
```powershell
$py = 'C:\Users\Yoru\.langcore-vts-kit\venv\Scripts\python.exe'
& $py pipeline/cli.py rig-base --config pipeline/configs/<char>.json
& $py pipeline/cli.py polish   --config pipeline/configs/<char>.json --hair-mode v1.5
```
What **`polish` (`v1.5`)** (`pipeline/stages/polish_rig.py`) automatically executes for ANY character (reading `base_rig/mesh_map.json` dynamically — zero hardcoded `ArtMesh*` IDs!):
1. **Preserves PSD2Live 3.8.2's native 9×5 XY head turn**: keeps balanced face axis, far-eye compression (`~83%`), near-eye preservation (`~103%`), and symmetric pitch — never overwrites with brittle hardcoded XY formulas!
2. **Commercial `drawOrder` normalization**: supports multi-curtain back hair (`back_hair 10`, `back_strand_R/L 12/13`, `twintail_R/L 16/18`, `ahoge 442`) and guarantees accessories (`hairpin_* >= 475`, `bow_head_* >= 480`) sit strictly ABOVE PSD2Live's auto-bumped front hair (`420..468`).
3. **Eliminates double eyebrows & bangs ghosts**: hides PSD2Live's desynced duplicate brow overlays (`brow_L/R（透过刘海）`) and `hair_bangs*（透过刘海）`.
4. **Fixes blink lower-eyelid slicing AND hollow-oval blink**: locks `eye_L/R_lashes_lower` geometry at open-eye rest (`dMin = 0.00 px`) AND restores `opacity = 0.0` on `0.0 < Open < 0.55` keys (`0.06, 0.15, 0.433`).
5. **Hides `mouth_teeth`** (when `polish.hide_teeth = true`) across all `ParamMouthOpenY` keys for clean anime mouths.
6. **Binds accessories cleanly**: 3-pass union-grid barycentric sync for interior hairpins (`barycentric_sync: true`, `<= 0.45 px` across all poses); rigid parent bind for exterior bows (`barycentric_sync: false`).
7. **`[v1.5]` Multi-Curtain Hair Gravity & 3.8.2-Calibrated Silky Physics (`pipeline/lib/hair_v15.py`)**:
   - `--hair-mode v1.5`: zeroes coarse `BackFollow`/`FrontFollow` Z hinges, authors smooth 9-key (`ParamAngleZ × ParamBodyAngleZ`) integrated gravity (`WarpGravV15_*`) with **cheek-side anti-clipping delay `0.35..0.68`** on `hair_side_L/R`, neck-coverage preservation on `back_hair`, and bundled host accessories (`0.00px` Z drift!).
   - Physics strictly calibrated to **PSD2Live 3.8.2 native 60Hz silky units** (`Radius 4.2..5.6, Accel 0.86..0.98, Scale 0.85..1.12`): scalp-draping locks (`hair_side_L/R`, `back_strand_L/R`) use zero-root-detach `C∞` 3-segment silky ribbons (`dTopY = 0px`); point-anchored locks (`twintail_L/R`, `ahoge`, custom `polish.strands`) use `canvas_rotation` ABOVE warps + **same-sign** nested `WarpTailV15_*` S-curve pendulums!
   - `--hair-mode v1.4`: keeps the classic 24-row C² `back_hair` drape + C-∞ single-arc `hair_side` drape + 3-segment silky ribbon physics.
8. **Tunes commercial physics curves + 8px solid-border (`a >= 24`) atlas color bleed** (`ring0 >= 95%`) + crisp VTS clamps & `EyeOpen` deadzone (`InputRangeLower = 0.18`).

### Stage 4 — Dual-Track Automated QA & Mandatory Practical Human Inspection
Never install to VTube Studio before inspecting **ALL critical poses** (`neutral_head`, `yaw_neg28_R`, `yaw_pos28_L`, `pitch_up_20`, `pitch_down_20`, **`diag_pos28_up20`**, **`diag_neg28_dn20`**, **`Z_pos20_backhair`**, **`Z_neg20_backhair`**, **`eye_almost_closed (0.06)`**, **`eye_half_blink (0.45)`**, **`eye_closed (0.0)`**, `brow_angle_test`, `mouth_open_smile`) and verifying live in VTube Studio:
```powershell
& $py pipeline/cli.py qa     --config pipeline/configs/<char>.json
& $py pipeline/cli.py render --config pipeline/configs/<char>.json --single
```

### Stage 5 — VTube Studio Packaging & Git Release
```powershell
& $py pipeline/cli.py release --config pipeline/configs/<char>.json --version v1.0 --apply-clamps --install
```
- Always install new characters/major versions into an **independent VTS slot** (never overwrite readonly baselines!).
- Verifies 100% SHA-256 on all installed files, builds CRC-verified `.zip`, and warns to switch models away & back if VTS is currently running.

---

## Top 10 Hard-Won Pitfalls & Exact Fixes (Codex Quick-Check)

| # | Symptom / Pitfall | Exact Root Cause | Permanent Fix in `v1.4` |
| :-: | :--- | :--- | :--- |
| 1 | **Two eyebrows appear when frowning/blinking** | PSD2Live's auto `brow_L/R（透过刘海）` only binds `ParamBrowLY` and misses `BrowAngle/Form/Spring` (`19.8 px` split!) | `polish` sets `brow_L/R（透过刘海）` `opacity = 0.0` (single crisp main brows only) |
| 2 | **Lower eyelid slices across iris on half-blink** | PSD2Live moves `eye_*_lashes_lower` UP `+25 px` at `Open=0.45` while `sclera` barely moves `+1.5 px` | `polish` locks lower-lash geometry to `Open=1.0` rest (`dMin = 0.00 px`) |
| 3 | **Hollow white/skin oval eyes right before full blink (`Open=0.06`)** | `keyform_apply(op="copy", channels=["geometry"])` ALSO copied `opacity=1.0` onto `Open=0.06` while iris hid behind upper lash! | **Two-step copy**: lock geometry first, then copy `opacity=0.0` from `Open=0.0` onto `0.0 < Open < 0.55` + set VTS `EyeOpenLower = 0.18` |
| 4 | **Hairpin / bow disappears behind hair after `rig-base`** | PSD2Live auto-bumps front hair to `drawOrder 420..468`, burying pins/bows configured at `408/419` | `polish` enforces semantic `drawOrder`: pins `>= 475`, bows `>= 480` |
| 5 | **Back hair kinks sharply at chest on `Z ±20°`** | `WarpDeformHairBackFollow` coarse `Z` hinge (`max\|d2\| = 41.2 px`) + excessive `14%` C/L/R physics stagger on one mesh | `polish` zeroes `BackFollow` Z hinge + authors 24-row C² upper-neck drape + `1.5%` C/L/R stagger (`Scale 0.55/0.65/0.72`) |
| 6 | **Front long side locks snap like bent straws at chin on `Z ±20°`** | `WarpDeformHairFrontFollow` coarse `Z` hinge (`max\|d2\| = 43.7 px`) + empty `WarpDeformPairHairSide` physics | `polish` zeroes `FrontFollow` Z hinge + authors C-∞ single-arc drapes (`tip_n ~ 0.55–0.58`) + 3-seg silky physics (`PolishSideL/R`) |
| 7 | **Duplicate side-hair ribbons (`66% IoU`) & faint jaw square** | Prompting NB3 for `hair_side_back` traced the same chest ribbons already in `hair_side_R/L` | `audit` Gate 2b auto-fails any hair pair with `IoU > 35%`; keep zero-duplicate 5-layer hair unless distinct inner hair exists |
| 8 | **Flat white horizontal stubs poke out during head turns** | Single-piece `hair_bangs` cropped horizontally behind `hair_side` | Split into `hair_bangs_center` + `hair_bangs_side_R/L` with complete tapered lineart; `audit` Gate 2 flags blunt cuts `>= 45 px` |
| 9 | **Unwanted white teeth in open anime mouth** | PSD2Live enables `mouth_teeth` opacity `1.0` when `ParamMouthOpenY > 0` | `polish` (`hide_teeth: true`) copies `opacity=0.0` from `ParamMouthOpenY=0` to all mouth keys |
| 10 | **Atlas bleed stuck at `80%` with dark halos** | Bleeding from `a > 0` lets faint dark-fringed AA pixels (`a = 1..23`) contaminate outer rings | `_bleed_atlas` bleeds 8px outward from **`a >= 24`** and overwrites RGB on `a < 24` (`ring0 >= 95%`) |
| 11 | **Center bangs overlap ON TOP of sweeping side hair** | `hair_bangs_center (438)` placed above `hair_side (415)` + `hair_bangs_center（透过刘海）` ghost at `462` | `polish` orders **`hair_bangs_center (412) < hair_bangs_side (425/428) < hair_side (435/438)`** and hides `hair_bangs_center（透过刘海）` |
| 12 | **Hairpin locked at `±22.5°` but jumps `45 px` at `±30°`** | `keyform_apply(op="reset")` zeroes old `±30` keys without removing them -> zombie zero keys between `-33.75` and `-22.5`! | `polish` syncs on the **UNION** grid `set(host_axes) \| set(acc_axes)` across 3 passes -> **`<= 0.45 px` across ALL 105 `(X × Y × Z)` poses!** |
| 13 | **Gray horizontal fade seam behind ear on extreme yaw** | `hair_crown_back` bottom feather sits behind ear + unclamped VTS `ParamAngleX ±45°` | `polish` hides redundant `hair_crown_back` (C² `back_hair` drape already locks crown!) AND writes safe VTS clamps (`X ±30, Y -22..20, Z ±20, ClampOutput=True`) |
