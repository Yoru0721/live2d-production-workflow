# Commercial Layer Stack, Naming, & Prompt Specification (`v1.5`)

## 1. Canonical Canvas & Resolution
- **Canvas**: `1728 x 2304` (2K portrait half-body, `3:4`) or `1728 x 3072` (knee-length `9:16`), `ppu = 1728`.
- **Color Mode**: 8-bit sRGB RGBA, straight (un-premultiplied) alpha, **native transparent background (`alpha = 0`)**.
- **Why 2K over 4K**: 4K textures alias heavily when zoomed out to normal streaming framing in VTube Studio; 2K + 8 px solid-border (`a >= 24`) atlas color bleed (`ring0 >= 95%`) stays crisp at both full-body and face close-up distances.

---

## 2. Commercial-Grade Draw-Order Stack (`v1.5` 5+ Layer Zero-Duplicate Depth Hair + Optional Multi-Curtain Back Hair, Back -> Front)

This stack prevents every major Live2D layering bug (hidden hairpins/bows, blunt horizontal bang stubs, duplicate side-hair ghosting, jaw shadow squares, ear gaps, shoulder/collar cuts), and in `v1.5` natively supports optional multi-curtain rear hair (`back_strand_R/L`, `twintail_R/L`) and `ahoge` for dual-segment S-curve whip physics:

| Draw Order | Layer Name | Real PSD2Live `layer_tags` | Critical Art Requirements |
| :---: | :--- | :--- | :--- |
| `10` | `back_hair` | `["hair", "back"]` | Full rear silhouette + crown dome behind head; continuous behind neck & shoulders |
| `12 / 13` | `back_strand_R / L` *(v1.5 optional)* | `["hair", "back"]` | Distinct inner rear long locks behind shoulders/torso (only split when hairstyle genuinely has separate inner drapes; gets independent 2-seg S-curve physics + `Z × BodyZ` gravity) |
| `15` | `legs_lower` | `["body"]` | Optional for knee-length models; overlaps `>= 30 px` behind skirt hem |
| `16 / 18` | `twintail_R / L` *(v1.5 optional)* | `["hair", "back"]` | Outer twin-tails / outer long rear curtains with complete tapered outlines (gets independent 2-seg S-curve whip + `Z × BodyZ` gravity) |
| `35` | `collar_back` | `["top"]` | Strictly **BEHIND `body_inner` (`35 < 40`)**; **concave** inner fold behind neck base matching `master_front.png` (never convex turtleneck hump) |
| `38` | `hair_crown_back` | `["hair", "back"]` | **Head-following rear skull dome**: derived from `back_hair` upper dome, smoothly faded to `0` below chin level (`~140 px` vertical feather). Moves solidly with head (`0.25x` damped) so tilts never detach crown from back hair |
| `40` | `body_inner` | `["top"]` | **Extend neck top `+30 px` upward** into head area (anti-decapitation on `Y` pitch / `Z` tilt); clean choker & collarbones with **ZERO outer sailor collar lip** baked onto neck sides |
| `42` | `skirt` | `["bottom", "skirt"]` | Continuous waist overlap behind jacket hem |
| `52 / 54` | `arm_R / arm_L` | `["arm", "right / left"]` | **Native-RGBA isolated sleeves**: smooth rounded shoulder caps tucked `+20 px` inside torso; **ZERO collar stripes/flaps** and **ZERO floating torso hem scraps** on inner sleeves! Watch canvas bottom `y=2304` on `3072`-tall models so fingertips are never flat-clipped |
| `60` | `jacket_torso` | `["top"]` | **Native-RGBA isolated torso**: **100% unbroken collar from left shoulder tip to right shoulder tip** (NEVER slice vertically through collar corners!), cleanly bounded along natural curved armhole seams down to the straight hem |
| `84 / 85` | `ear_L / ear_R` | `["ear", "left / right"]` | Full intact earlobes tucked `>= 12 px` behind `face_base`; bilaterally symmetric within `<= 2 px` from face centerline |
| `90` | `face_base` | `["face"]` | Skin-only clean face; zero brows/eyes/mouth/bangs/hair-shadows baked in |
| `95` | `cheek_blush` | `["face", "detail", "blush"]` | Soft toggleable blush (`ParamCheek`) |
| `100..235` | Nose, Eyes, Mouth | See `_template.json` | 7-layer hand-drawn eyes (`sclera`, `iris`, `highlight_main/sub`, `lashes_lower`, `lashes_upper`, `crease`, `closed`) + 6-layer mouth (`cavity`, `tongue`, `teeth` [hidden by `polish` if anime-clean], `lip_open`, `pout`, `closed`) |
| `375` | `hair_shadow_face` | `["face", "detail"]` | **Deterministic soft forehead bangs shadow**: built from front-hair union shifted `+14 px` down, Gaussian blurred `7 px`, tinted soft cool lavender-rose (`#9E7C94`, max alpha `~28%` normal blend for 100% Cubism/VTS parity), masked inside `5 px`-eroded `face_base`, **AND faded to `0` above lower cheek/jaw (`y_fade` ending right below eye level)** so zero cheek box appears! |
| `390 / 400` | `brow_R / brow_L` | `["brow", "right / left"]` | Clean stroke only — zero stray eyelid crease below the brow (`polish` hides PSD2Live's desynced `brow_*（透过刘海）` copies!) |
| `412` | `hair_bangs_center` | `["hair", "front"]` | Central forehead bangs cluster ONLY — sharp pointed strand tips & complete dark outlines on left/right edges (ZERO blunt horizontal temple cuts!) |
| `425 / 428` | `hair_bangs_side_R / L` | `["hair", "front", "side", "right / left"]` | Left & right temple/cheek-framing front bangs clusters with complete dark outlines & tapered cheek tips; accessories painted out cleanly; crown parting root softly feathered |
| `435 / 438` | `hair_side_R / L` | `["hair", "front", "side", "right / left"]` | Unbroken long chest-draping ribbons from crown parting to natural tapered chest tips (zero diagonal shoulder chop). **NEVER** create a duplicate `hair_side_back` tracing these same ribbons (`audit` Gate 2b rejects `IoU > 35%`!) |
| `442` | `ahoge` *(v1.5 optional)* | `["hair", "front"]` | Upward cowlick with root near scalp (`pivot ~ [0.4, 0.92], tip ~ [0.6, 0.05]`); gets upward 2-seg S-curve bounce automatically in `hair_mode: v1.5` |
| `475` | `hairpin_*` | `["headwear"]` | **MUST be `>= 475` (above PSD2Live's `420..468` front hair & through-bangs overlays!)**. Synced to host side-bangs via 2-pass barycentric `polish` |
| `480` | `bow_head_R / L` | `["headwear", "right / left"]` | **Front-most outer layer (`>= 480`)**. Rigid-bound to host side-bangs parent deformer (never barycentric-extrapolated outside host hair silhouette!) |

> **Left / Right naming convention (Cubism standard)**: `L` = character's left (screen right), `R` = character's right (screen left).
> **PSD2Live Tag Format**: ALWAYS use real list tags (`["hair", "front"]`, `["brow", "left"]`, `["top"]`), **NEVER** dotted strings (`"hair.front"`). Copy directly from `pipeline/configs/_template.json`.

---

## 3. Native Transparent RGBA + Canvas Lock Prompt Standard (Generator-Agnostic)

> **Generator Choice (`v1.5`)**: Do **NOT** hard-lock a single generator. Both **Nano Banana 3** and **Astra / GPT Image** (especially combined with local close-up crops from `plan-layers` + `detail-budget` + `fit-layers` source RGB color restoration) as well as hand-painting are supported. Compare candidates objectively via `verify-sheets`, `fit-layers` 5× diff heatmaps, and human art sign-off.

### 3.1 Primary Rule: Native Transparent RGBA PNG + Sentence-Start Canvas Lock (NEVER start with `#FFFFFF` or `#00FF00`!)
Because image generators lack a standalone alpha flag, **the prompt itself determines whether output is a lossless 8-bit RGBA `.png` or a lossy `.jpg`!**
- Asking for a solid `#FFFFFF` or `#00FF00` background first causes lossy `.jpg` **4:2:0 chroma subsampling**, smearing dark anime lineart and light hair tips into unremovable olive/gray fringes.
- Putting the **Canvas lock** block at the **VERY START** of every isolated layer prompt prevents auto-zooming and recentering.

Copy **both blocks word for word** into every isolated layer prompt (substitute exact aspect ratio e.g. `3:4` or `9:16`):

```text
Canvas lock: preserve 100% of the exact full-canvas framing of the reference image
(same aspect ratio, pixel coordinates, scale, and empty margins).
Do not crop, zoom, resize, rotate, or recenter the part; it must sit at the exact
pixel coordinates where it sits in the reference so it stacks directly onto the
master sheet with 0-2px alignment.

Output: a lossless PNG with a completely transparent background and a true alpha channel.
Everything outside the requested part must be fully transparent (alpha 0).
No checkerboard grid pattern, no solid white, black, grey, or green background,
no drop shadow, no ground shadow, no frame or border.
```

### 3.2 Recommended Functional Split Groups (Pass `master_front.png` as exact reference)
1. **Group A — Open-Eye Bangs-Free Face (`native_face_open.png`)**:
   - Exact face, ears, eyebrows, open eyes, nose, neutral closed mouth, and neck/torso with **ALL front bangs, side locks, hairpins, and bows completely removed** (reveals full brows, full upper lashes, forehead skin, and cheek-connected ears).
2. **Group B — Clean Featureless Face Base (`native_face_clean.png`)**:
   - Exact match to reference face shape, blush, and chin line with **NO eyes, NO eyebrows, NO nose, NO mouth, NO bangs, NO hair shadows**.
3. **Group C1 — Central Forehead Bangs (`v4_hair_bangs_center.png`)**:
   - Extract ONLY the central forehead bangs cluster (between the left and right temples, from the crown parting down to sharp pointed tips near the eyebrows/upper lashes). Give BOTH left and right outer edges complete dark anime outlines tapering smoothly from the scalp parting — **NO blunt horizontal cuts**. Remove temple hair, side locks, back hair, hairpins, bows, face, and body completely.
4. **Group C2 — Temple & Cheek-Framing Side Bangs (`v4_hair_bangs_sides.png`)**:
   - Extract ONLY the left and right temple & cheek-framing front bangs clusters (from crown parting down past the temples curving to tapered tips beside the cheeks, plus outer temple wisps). Paint OUT hairpins and bows as continuous matching hair strands. Leave the central forehead bangs area completely EMPTY (`alpha = 0`), with complete crisp outlines on both inner and outer strand edges — **NO blunt horizontal stubs**. Split cleanly into `hair_bangs_side_R` & `hair_bangs_side_L` with a soft `~48 px` crown parting overlap hidden beneath `hair_bangs_center`.
5. **Group D — Long Chest-Draping Front Side Locks (`native_hair_side.png`)**:
   - ONLY the left and right long chest-draping front side ribbons drawn as complete unbroken strands from crown parting down over shoulders/collar to sharp tapered chest tips (NO shoulder chop).
   - *(Anti-Duplication Rule)*: Do **NOT** generate a separate `hair_side_back` sheet unless the character genuinely has distinct inner under-cheek hair that does NOT trace `native_hair_side.png` (`audit` Gate 2b enforces `IoU <= 35%`).
6. **Group E — Full Rear Back Hair (`native_back_hair.png`)**:
   - ONLY the full back hair silhouette continuous across the crown, behind the neck, and behind shoulders/torso with no center hole. Derive `hair_crown_back.png` deterministically in Python by feathering `back_hair` smoothly to `0` below chin level.
7. **Group F — Native-RGBA Upper Body Trio (`native_jacket_torso`, `native_arms_sleeves`, `native_body_inner`) & Detached Accessories**:
   - **NEVER** slice collar corners vertically or paste outer collar flaps onto `body_inner`:
     - `native_jacket_torso.png`: 100% unbroken collar from outer shoulder corner to outer shoulder corner, bounded along natural curved armhole seams, empty V-neck opening.
     - `native_arms_sleeves.png`: clean isolated sleeves & hands with rounded shoulder caps tucked `+20 px` inside torso (NO collar stripes, NO floating torso hem scraps; preserve intact fingertips on `3072`-tall models).
     - `native_body_inner.png`: tall neck (`+35 px` above chin), choker, collarbones, and inner camisole ONLY (NO outer collar flaps; place `collar_back` behind `body_inner` at `z=35 < 40`).
   - Detached `hairpin_*` and `bow_head_*` on dedicated native-RGBA sheets; alternate expression sheets (`smile_open`, `pout_shy`) with bangs removed for clean closed-eye & mouth extraction.

### 3.3 Fallback `#00FF00` Chroma Green (ONLY if a backend refuses native alpha)
Use ONLY when a backend returns opaque RGB even with §3.1. Pass through `rigkit.chroma_key_green()` (3-pass Chebyshev K→F edge unmixing). Never use green chroma on characters with green hair/clothes.

---

## 4. Mandatory `rigkit` Pre-Check + `v1.5` Dynamic Planning, Close-Up Budget, Source RGB Color Restoration (`fit-layers`) & Pre-Rig Audit Gate
1. **Dynamic layer planning & close-up budgeting (`plan-layers` & `detail-budget`)**:
   - Use `plan-layers` to dynamically tailor the layer stack (including multi-curtain rear hair `back_strand_L/R`, `twintail_L/R`, `ahoge`, braids, scarves) and slice zero-stretch ratio-padded crops (`crops/`) + `requests.json`.
   - Use `detail-budget` to verify effective pixel sampling margins (`>= 1.0`) for eyes/face/bangs/collar across 2K/4K/8K canvases, and `--tiles --target-edge 4096|8192` to resample high-res local close-ups ONCE directly into the target canvas without downscaling through a low-res intermediate.
2. **Verify raw sheets (`pipeline/cli.py verify-sheets`)**: lossless PNG, native `alpha == 0`, zero checkerboard, clean Canvas-Lock alignment against `master_front.png`.
3. **Hand-drawn eye extraction (`pipeline/lib/eye_extract.py`)**: adaptive color detection (works on any iris hue), `mid_iris_px <= 5` on upper lashes, harmonic Laplacian diffusion under removed highlights, clean single-arc lower lashes & crease (subtract dilated upper lash from crease to avoid duplication!).
4. **`[v1.5]` Visual Fidelity Alignment & Source RGB Restoration (`pipeline/cli.py fit-layers` / `pack-psd --fit`)**:
   - Processes visible layers front-to-back against `master_front.png` (foreground protects occluded underpaint beneath!).
   - Searches bounded integer shifts (`align`) and restores exact source RGB strictly on 3×3 eroded opaque interior pixels within `max_color_delta <= 24` (`restore`), keeping original alpha, antialiased edges, alternate expressions, and shadows untouched.
   - Emits `diff_5x_before.jpg` and `diff_5x_after.jpg` 5× Inferno heatmaps to lock art-style consistency back to `master_front.png`.
5. **Full audit & Human Sign-Off (`pipeline/cli.py audit` + `pack-psd --fit`)**:
   - Emits **`audit/rest_5x_diff_heatmap.jpg`** + per-layer visible MAE ranking, passes Gate 2 (zero blunt unstroked scissor cuts `>= 45 px`) and Gate 2b (zero duplicate hair layers `IoU > 35%`).
   - Generates **`audit/all_parts_atlas.png`** (every layer numbered `#01..#NN` with name, `z`, size, and coordinates on dark/checkerboard tiles) + `audit/parts_closeup_sheet.png`.
   - **STOP and get user sign-off on `all_parts_atlas.png` + `diff_5x_after.jpg` + `<char>.psd` BEFORE running `rig-base`!**
