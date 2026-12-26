# PSD2Live Rigging, Physics, Pitfall Catalog, & QA Playbook (`v1.5`)

Hard-won rules, exact PSD2Live API patterns, and verified root causes distilled across **`Shiro-v1 -> v4.3.2` (`yoru-chann` reference workflow)** and commercial reference **`DeepSeek-chan` (大肥鱼)**.

---

## 1. PSD2Live MCP API Quick Reference & Traps

- **`rig_deform` operation cap**: max **16 operations** per single `change` entry. Batch into chunks if targeting >16 selections, or prefer a single analytical `"type": "curve"` op.
- **`curve` axis semantics (CRITICAL)**:
  - `{"type": "curve", "axis": "x", "controls": [c0, c1, c2, c3]}` bends **X displacement smoothly as a cubic Bezier along Y (top -> bottom)**.
  - `{"type": "curve", "axis": "y", "controls": [c0, c1, c2, c3]}` bends **Y displacement along X (left -> right)** — DO NOT use `axis: "y"` for vertical top-to-bottom hair lift! For vertical tracking (`ParamAngleY` or temple `ly`), use uniform `{"type": "translate", "delta": [0.0, dy / bh]}`.
- **NEVER use stepped `selection.rect` bands on high-row Bezier warps**:
  - Grouping 19–49 lattice rows into flat `selection.rect` translate strips makes every strip flat inside and discontinuous at boundaries -> multi-segment washboard ripples (`signFlips = 5..9, max|d2| = 6 px`).
  - Always use pure **`C-infinity` single-arc `curve(axis="x")`** with `controls = [0.0, 0.0, c2, c3]` (zero root displacement AND zero root slope).
- **`workspace_inspect` request schema**:
  - Pass `{"scope": "objects", "target": "mesh:..."}` (do **NOT** pass `"state"` inside `workspace_inspect` — throws `unknown field`).
- **`keyform_apply` traps (CRITICAL — caused two real bugs in Shiro-v4!)**:
  - `keyform_apply` does **NOT** accept an `"opacity"` field on `"op": "set"` directly (`unknown field`). To zero opacity across keys (e.g. `mouth_teeth`), set static `opacity = 0.0` via `rig_edit_structure` AND use `"op": "copy"` from a key where opacity is already `0.0` (e.g. `ParamMouthOpenY = 0.0`) with `"channels": ["opacity"]`.
  - **CRITICAL COPY TRAP**: Calling `keyform_apply(op="copy", from={ParamEyeLOpen: 1.0}, key={ParamEyeLOpen: 0.06}, channels=["geometry"])` ALSO copies `opacity = 1.0` onto `Open = 0.06` in PSD2Live 3.8.2! If you lock lower-eyelid geometry from `Open = 1.0`, you **MUST** follow up with a second copy from `Open = 0.0` (`opacity = 0.0`) onto all intermediate keys `0.0 < v < 0.55` (`0.06, 0.15, 0.433`) so lower lashes never draw a hollow empty eye oval right before full blink!
  - When writing dense per-vertex key grids (`attach_sync`), seed ALL grid keys first (`keyform_apply op="seed"`) before applying `rig_deform`.
- **`object_edit_appearance`**:
  - `action: "bind"` works on `kind: "mesh"` (`space: "canvas"`) to reparent a mesh cleanly to another deformer.
  - **Always reset old mesh-local keys** (`keyform_apply op="reset", all_keys=True`) right after rebinding a `headwear` mesh to a hair deformer so old headwear XY keys don't fight the new host parent!
- **`author_axis` on blend shapes**:
  - Never call `author_axis` directly on an existing `blend_shape` parameter. Create a regular parameter (`min=-1, default=0, max=1`) and bind physics output to it.
- **VTube Studio `ScreenButton` bug**:
  - PSD2Live writes `"ScreenButton": 0`, breaking VTS hotkey loading. Always normalize to `1..8` or `-1` (handled by `release_vts.py`).

---

## 2. Verified `Shiro-v4` + `DeepSeek-chan` Pitfall Catalog (Handled Automatically by `pipeline/cli.py polish`!)

> **For Codex / Automated Runs**: Do NOT hand-code these fixes from scratch. Run `pipeline/cli.py polish -c pipeline/configs/<char>.json` right after `rig-base` — it resolves every mesh ID dynamically from `base_rig/mesh_map.json` and applies all 9 fixes below cleanly.

### Pitfall 1: Double Eyebrows When Frowning, Raising Brows, or Blinking
- **Root cause**: PSD2Live's automatic "透过刘海" generator creates `brow_L（透过刘海）` and `brow_R（透过刘海）` bound ONLY to `ParamBrowLY/RY`, omitting `ParamBrowLAngle`, `ParamBrowLForm`, `ParamBrowLSpring`, and `ParamEyeLOpen`. Any slight brow angle splits them from the main brows by **`~19.8 px`**.
- **Fix**: Set `brow_L（透过刘海）` & `brow_R（透过刘海）` static `opacity = 0.0`. Keep only the single main `brow_L / brow_R` (while `eye_L/R_lashes_upper（透过刘海）` have `0.00 px` diff and can safely remain at `opacity = 0.25`).

### Pitfall 2: Lower Eyelid Cutting Horizontally Across Iris on Half-Blink + Hollow Eye Oval at `Open = 0.06`
- **Root cause A**: PSD2Live pushes `eye_L/R_lashes_lower` UP `+25 px` at `ParamEyeOpen = 0.45` while `eye_L/R_sclera` only rises `+1.5 px`, slicing a brown line straight across the red iris.
- **Root cause B**: Locking `lashes_lower` geometry from `Open = 1.0` accidentally copied `opacity = 1.0` onto `Open = 0.06` (where the iris/sclera already hid inside the upper lash), creating a blank skin-colored oval.
- **Fix (Two-Step)**:
  1. Copy geometry from `Open = 1.0` to all `ParamEyeL/ROpen` keys (`dMin = 0.00 px` — zero iris slicing).
  2. Copy `opacity = 0.0` from `Open = 0.0` onto all `0.0 < v < 0.55` keys (`0.06, 0.15, 0.433`) so lower lashes fade smoothly (`0.00 @ <=0.43 -> 0.51 @ 0.72 -> 1.00 @ 1.00`).
  3. Set VTS `EyeOpenLeft / Right` `InputRangeLower = 0.18` (crisp blink close without lingering at `0.06`).

### Pitfall 3: Hairpins & Bows Disappearing Behind Front Hair After `rig-base`
- **Root cause**: PSD2Live auto-assigns `drawOrder 420..468` to split front hair & `透过刘海` meshes, burying `hairpin_X` (`408`) and `bow_head_L` (`419`) underneath `hair_bangs_side_L` (`450`)!
- **Fix**: Always enforce semantic draw orders post-rig: `hair_side (415/418) < hair_bangs_side (425/428) < hair_bangs_center (438) < 透过刘海 (462..468) < hairpins (475) < bows (480)`.

### Pitfall 4: Sharp Mid-Back & Chin-Level Hair Kinks (`折断感`) on `ParamAngleZ`
- **Root cause A (`back_hair`)**: PSD2Live puts a coarse `ParamAngleZ` hinge on `WarpDeformHairBackFollow` at chest height (`max|d2| = 41.2 px`, sharp reversal!) AND high `C/L/R` physics stagger (`14%`) shears a single continuous `back_hair` mesh against itself.
- **Root cause B (`hair_side_L/R`)**: PSD2Live puts a coarse `ParamAngleZ` hinge on `WarpDeformHairFrontFollow` at chin height (`max|d2| = 43.7 px`, snapping like a bent straw!) AND leaves `WarpDeformPairHairSide` with `axes = {}` (zero side-lock physics).
- **Fix**:
  1. Zero `ParamAngleZ` geometry on `WarpDeformHairBackFollow`; author 24-row C² cubic Hermite `WarpPolishBackDrape` centered at chin/upper-neck (`mid_y ≈ face_bottom`, `amp ≈ 0.375` for tall knee-length hair or `0.48` for half-body hair; verify monotonic `dx`, `max|d2| <= 20 px`, `0` flips).
  2. Zero `ParamAngleZ` geometry on `WarpDeformHairFrontFollow`; author C-∞ single-arc `curve(axis="x")` drapes (`tip_n ≈ 0.55–0.58, mid_ratio = 0.25`) on `hair_side_L/R` (and gentle `0.14` drapes on `hair_bangs_side_L/R` bundled with bound accessories!).
  3. Author C-∞ 3-segment silky ribbon physics (`PolishSideL/R`, `s_mul = 0.55/0.50`, staggered `fac = 1.04/0.91`) on `hair_side_L/R`.
  4. Tune `BackHair` physics to the silky zero-kink recipe (`Shiro-v4`): **`1.5%` C/L/R stagger** (`0.985 / 1.000 / 1.015`), progressive **`Scale = 0.55 / 0.65 / 0.72`**, `Mobility = 0.76 -> 0.80 -> 0.83`, `Delay = 1.02 -> 1.10 -> 1.18`, `Acc = 0.98 -> 0.92 -> 0.88`.
  5. Tune `HairBangsCenter` to calm **`2%` stagger** (strip `ParamEyeL/ROpen` blink inputs!) and damp `HairCrownBack` to `0.25x` so the skull dome stays rock-solid.

### Pitfall 5: Accessory Extrapolation Exploding Outer Bows & Zombie `±30°` Zero Keys on Hairpins
- **Root cause A**: Running barycentric surface sync (`attach_sync_keys.mjs`) on an accessory whose vertices hang **outside** the host mesh's triangles (like `bow_head_L` sticking out past the right edge of `hair_bangs_side_L`) extrapolates wild linear deltas (`maxDrift = 51 px`).
- **Root cause B**: Calling `keyform_apply(op="reset", all_keys=True)` on `hairpin_X` resets old `±30°` key deltas to `0` **without deleting the `±30°` key coordinates**, so syncing only the host's `9×5` grid (`±33.75, ±22.5, ...`) leaves zombie `0`-delta keys at `±30°` (`45.5 px` jump!).
- **Fix**: Use `barycentric_sync: true` ONLY for interior accessories (`hairpin_X`) using the **UNION** of host & accessory axes (`sorted(set(host_x) | set(acc_x))`) across 3 passes (`<= 0.45 px` across all 105 `X × Y × Z` poses!). For exterior bows (`bow_head_L`), use `barycentric_sync: false` (clean rigid parent bind + include in the host's Z-drape warp!).

### Pitfall 5b: Center Bangs Overlapping Side Hair & Behind-Ear Horizontal Fade Seam
- **Root cause A**: Placing `hair_bangs_center` above `hair_side_R/L`, or leaving PSD2Live's `hair_bangs_center（透过刘海）` at `z = 462`, paints center forehead locks ON TOP OF the sweeping cheek side locks.
- **Root cause B**: Keeping a separately faded `hair_crown_back` behind `ear_L/R` exposes a horizontal gray fade edge behind the ear at extreme yaw (especially if VTS `ParamAngleX` is unclamped at `±45°`).
- **Fix**: Enforce `hair_bangs_center (412) < hair_bangs_side_R/L (425/428) < hair_side_R/L (435/438) < hairpin_* (475) < bow_head_* (480)`, hide `hair_bangs_center（透过刘海）` & redundant `hair_crown_back` (since C² `back_hair` drape already locks the crown cleanly), and always write VTS safe clamps (`X ±30, Y -22..20, Z ±20, Body ±8, ClampOutput=True`) inside `polish_rig.py`.

### Pitfall 6: Atlas Color Bleed Failing at `ring0 = 80%` With Dark Halos
- **Root cause**: Bleeding outward from `alpha > 0` leaves dark-fringed semi-transparent AA pixels (`alpha = 1..23`) untouched as seed pixels, poisoning the outer ring.
- **Fix**: Seed bleed from **`alpha >= 24`**, run 8 iterations of 8-neighbor averaging, and write the bled RGB onto ALL pixels with `alpha < 24` (`ring0 >= 95%`, `dark_fringe = 0`).

### Pitfall 7: Unwanted White Teeth in Open Anime Mouth
- **Root cause**: PSD2Live shows `mouth_teeth` (`op = 1.0`) whenever `ParamMouthOpenY > 0`.
- **Fix**: Keep `polish.hide_teeth: true` (default) to copy `opacity = 0.0` from `ParamMouthOpenY = 0.0` onto all mouth keys. Set `false` only if the character explicitly needs visible teeth.

---

## 2.5 `v1.5` Multi-Curtain Hair Gravity & 3.8.2-Calibrated Silky Physics (`hair_v15.py`)

In `v1.5`, we **keep PSD2Live 3.8.2's native 9×5 XY head-turn rig intact** (real VTS testing proved PSD2Live 3.8.2's native face axis, far-eye compression, and symmetric pitch outperform hardcoded 3.6.7 XY formulas!) and focus `v1.5` rigging upgrades on multi-curtain hair dynamics:

- **`--hair-mode v1.5` (`pipeline/lib/hair_v15.py`)**:
  1. **Smooth 9-Key Integrated Gravity (`WarpGravV15_*`, `ParamAngleZ × ParamBodyAngleZ`)**:
     - Dedicated `canvas_warp` directly above each hair layer (`back_hair`, `back_strand_L/R`, `twintail_L/R`, `hair_side_L/R`, `hair_bangs_*`), bundling hosted accessories (`hairpin_*`, `bow_head_*`) into the host hair's gravity warp for `0.00px` Z drift.
     - Cheek-side anti-clipping delay (`0.35..0.68`) on `hair_side_L/R` when tilting toward the face; neck-coverage preservation on `back_hair`.
  2. **Zero-Root-Detach Silky Physics (Strictly Calibrated to PSD2Live 3.8.2 60Hz Units!)**:
     - **CRITICAL UNIT TRAP**: Never copy PSD2Live 3.6.7 pendulum lengths (`17..25`) or `Acceleration = 1.47` into 3.8.2 — they explode in VTS! Always use PSD2Live 3.8.2 silky units (`Radius 4.2..5.6, Mobility 0.72..0.85, Delay 0.84..1.12, Acceleration 0.86..0.98, Scale 0.85..1.12`).
     - **Scalp-draping ribbons (`hair_side_L/R`, `back_strand_L/R`)**: use `C∞` 3-segment silky ribbon warps (`controls=[0, 0, c2, c3]`, `dTopY = 0.00px` locked to scalp, all segments same-sign!).
     - **Point-anchored strands (`twintail_L/R`, `ahoge`, custom `polish.strands`)**: place `RotV15_*` (`canvas_rotation` at canvas-pixel root pivot) **ABOVE** `WarpGravV15_*` (obeying Cubism 4's `Rotation → Warp` law!) + **same-sign** nested `WarpTailV15_*` S-curve bend!
- **`--hair-mode v1.4`**: keeps the classic 24-row C² `back_hair` drape + C-∞ single-arc `hair_side` drape + 3-segment silky ribbon physics.

---

## 3. VTube Studio Safe Angle Clamps (`.vtube.json`)

| Parameter | Input Range | Output Range | `ClampOutput` | Purpose |
| :--- | :---: | :---: | :---: | :--- |
| `ParamAngleX` | `-30 ~ 30` | `-30 ~ 30` | `True` | Prevent ±45° distortion / ear separation |
| `ParamAngleY` | `-30 ~ 30` | `-22 ~ 20` | `True` | Prevent neck-jaw stretch on extreme pitch |
| `ParamAngleZ` | `-30 ~ 30` | `-20 ~ 20` | `True` | Keep neck/collar/hair drape cleanly within bounds |
| `ParamBodyAngleX/Y/Z` | `-30 ~ 30` | `-8 ~ 8` | `True` | Gentle torso follow without collar shear |
| `ParamEyeLOpen/ROpen` | `0.18 ~ 0.85` | `0 ~ 1` | `True` | Crisp webcam blink close without lingering at `0.06` |
| `ParamMouthOpenY` | `0.08 ~ 0.75` | `0 ~ 1` | `True` | Webcam mouth closed deadzone calibration |

---

## 4. Diff-Budget & Release Checklist
- **Diff-budget rule**: if a pass only edits textures, assert only `texture_00.png` changed; if a pass only edits rigging/physics, assert only `.moc3` / `.physics3.json` changed.
- **VTS running-process trap**: VTube Studio overwrites `*.vtube.json` on exit if the model is loaded. Always check for running `VTube Studio.exe` and instruct the user to switch to another model and back instead of closing VTS.
- **Mandatory Practical Visual QA Stills Before Shipping (followed by live VTS tracking review)**: `neutral_head`, `yaw_neg28_R`, `yaw_pos28_L`, `pitch_up_20`, `pitch_down_20`, `diag_pos28_up20`, `diag_neg28_dn20`, `Z_pos20_backhair`, `Z_neg20_backhair`, `eye_almost_closed (0.06)`, `eye_half_blink (0.45)`, `eye_closed (0.0)`, `eye_look_DL`, `brow_angle_test (BrowAngle=1.0)`, `mouth_open_smile`.
