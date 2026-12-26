---
description: Live2D 项目工作区规则、最终版本索引、可复用 VTS 制作流水线 CLI（v1.5）与防坑约束清单
---

# Live2D 项目规则（`D:\playground\Live2D`）

本工作区用于统筹 `Char2Shiro`（`Shiro-v4`，原 `yoru-chann` 演示标杆）及后续所有新角色的 **Live2D → VTube Studio（Cubism 4）** 全流程制作、QA 门禁验证与版本发布。

- **已接入 Workspace Skill（`v1.5`）**：[.agents/skills/live2d-production-workflow/SKILL.md](./.agents/skills/live2d-production-workflow/SKILL.md)
- **拆图层级与原生透明提示词规范**：[.agents/skills/live2d-production-workflow/references/layer-and-prompt-spec.md](./.agents/skills/live2d-production-workflow/references/layer-and-prompt-spec.md)
- **PSD2Live 绑骨、避坑手册与 QA 规范**：[.agents/skills/live2d-production-workflow/references/psd2live-playbook.md](./.agents/skills/live2d-production-workflow/references/psd2live-playbook.md)
- **可复用生产流水线**：[pipeline/README.md](./pipeline/README.md)（脱离语核 Studio，以标准 2K 分层 `.psd` 为中枢，直出官方 Cubism 4 `.moc3` 模型包）
- **配置模板（已升级至 v1.5 动态拆层 + 原色补色 + 多帘头发，沿用 3.8.2 原生头转 XY）**：[pipeline/configs/_template.json](./pipeline/configs/_template.json)

---

## 1. 当前成品与核心目录索引

- **`Shiro-v4`（`shiro-v4.3.1-blink-clean`，演示标杆样本）**：
  - 配置：[pipeline/configs/shiro_v4.json](./pipeline/configs/shiro_v4.json)（46 层零重复 5 层纵深头发 + `C²` 颈后重力垂坠 + `C∞` 3 节丝绸侧发 + 干净眨眼 + 单副主眉 + 去牙齿）
  - VTS 目录：`E:\SteamLibrary\steamapps\common\VTube Studio\VTube Studio_Data\StreamingAssets\Live2DModels\Shiro-v4`
- **历史只读对照版本（严禁覆写）**：
  - VTS 中的 `Shiro-v1`、`Shiro-v3`；磁盘上的 `char2_shiro_v20_baseline` 及历史版本目录。新角色或新大版本一律使用独立目录与独立 VTS 槽位。
- **本地工具链**：
  - PSD2Live & Cubism Core：`D:\path\to\psd2live\tools`
  - 虚拟环境 Python：`C:\Users\<user>\.langcore-vts-kit\venv\Scripts\python.exe`
  - `vts-kit/lib`：`D:\path\to\vts-kit\lib`

---

## 2. 必须遵守的硬约束（`v1.5`）

1. **脱离语核 Studio，以 `.psd` 为标准中枢，直出官方 `.moc3`（先人工审核 PSD 再绑骨！）**：
   - 本机已配备无头 `psd2live-3.8.2`，可直接编译官方 `.moc3`（**严禁**宣称需要 Cubism Editor 桌面端或改做 HTML 2.5D）。
   - **美术阶段**：`master_front.png → [可选] plan-layers（动态拆层规划 + 无拉伸局部裁片）→ [可选] detail-budget（局部特写 2K/4K/8K 像素预算 & --tiles 单次高清直拼）→ 透明拆图 → verify-sheets → fit-layers（v1.5 由前向后整像素对齐 + 3×3 内部安全原色回填补色 + 前后 5× 差异热力图）→ audit（5× 静止回拼差异热力图 + 全量部件命名总览图 all_parts_atlas.png + Gate 2 平切口 + Gate 2b 重复头发 IoU>35%）→ pack-psd --fit`。
   - **强制人工签收闸口**：交付 `audit/all_parts_atlas.png` + `layer_fit/diff_5x_after.jpg` + `<char>.psd` 给用户过目，**未获确认绝不启动 `rig-base`**！
2. **拆图与抠像红线（不锁死单一生图模型）**：
   - **暂不锁死 Nano Banana 3**：支持 NB3、Astra / GPT Image（配合局部特写裁片与 `fit-layers` 原色补色）及手绘透明素材，统一加句首 **Canvas Lock + Native Transparent RGBA PNG** 逐字块（严禁先要纯白或 `#00FF00` 绿幕），以 `verify-sheets`、`fit-layers` 5× 热力图和人工签收为客观准绳。
   - **多层次零重复商业纵深头发（`v1.5` 支持多帘后发）**：`back_hair (10)` + 可选多帘后发 `back_strand_R/L (12/13)` / `twintail_R/L (16/18)` + `hair_crown_back (38)` + `hair_shadow_face (375，下颊/下颌上方淡出至 0，法线半透明防渲染差异)` + `hair_bangs_center (412)` + `hair_bangs_side_R/L (425/428)` + `hair_side_R/L (435/438)` + 可选 `ahoge (442)`；**严禁**把 `hair_side` 重复抽成 `hair_side_back`（`IoU <= 35%`）。
   - **上衣 / 双袖 / 内颈三件套必须独立原生透明拆出**：完整衣领尖、圆润肩头零下摆碎屑、高颈 `+30px` 且 `collar_back (35) < body_inner (40)`。
   - **手绘眼部提取**：统一用 `pipeline/lib/eye_extract.py`，保留原画手绘睫毛与虹膜渐变。
3. **沿用 PSD2Live 3.8.2 原生 9×5 头部 XY 转头 + `pipeline/cli.py polish`（`v1.5` 多帘头发 + 9 大经典 VTS 防坑）**：
   - **头部 XY 旋转**：**沿用 PSD2Live 3.8.2 原生 9×5 头部转头逻辑**（实机验证中轴端正、远近眼比例均衡、俯仰对称，绝不强行用外部经验公式覆盖）；
   - **多帘头发与 3.8.2 丝绸物理（`--hair-mode v1.5`）**：清零前后发粗硬 `ParamAngleZ` 折角，写入 9 键（`ParamAngleZ × ParamBodyAngleZ`）平滑积分重力（侧发贴脸侧延迟弯曲防穿脸 + 后发颈后遮挡防露缝 + 宿主发饰共享 0px Z 漂移）+ 严格按 **PSD2Live 3.8.2 实机 60Hz 丝绸单位**（`Radius 4.2~5.6`、`Accel 0.86~0.98`）校准的物理：贴头皮长发（`hair_side_L/R`、`back_strand_L/R`）用发根零脱节 `C∞` 3 节丝绸带，独立发结（`twintail_L/R`、`ahoge`、自定义 `polish.strands`）用 `RotV15`（置于 Warp 之上）+ 同号 `WarpTailV15` S 弯；亦可用 `--hair-mode v1.4` 回退经典单弧模式；
   - 语义化 `drawOrder`（发夹 `>= 475`、蝴蝶结 `>= 480`）、隐藏脱节双眉 `brow_L/R（透过刘海）`、两步法修下眼睑眨眼（几何锁死 + `Open < 0.55` 淡出 + VTS `EyeOpenLower = 0.18`）、按需隐藏 `mouth_teeth`、3-pass 并集网格发饰贴面同步（`<= 0.45px`）、8px 实像素外扩溢色（`a >= 24`，`ring0 >= 95%`）。
4. **实战与人工验收为准**：安装 VTS 前必须过 `qa` + `render`，并肉眼核验 `yaw ±28°`、`pitch ±20°`、斜角 `diag_pos28_up20 / diag_neg28_dn20`、`Z ±20°` 全身后发、`eye_almost_closed (0.06)`、`eye_half_blink (0.45)`、`eye_closed`、`brow_angle_test`、`mouth_open_smile`，最终在 VTube Studio 实机面捕验收。
5. **VTube Studio 覆写防坑**：同步用 `release --install`（SHA-256 校验）。若 VTS 正在运行，提醒用户在 VTS 里**先切其他模型再切回**重载，不要直接关软件以免覆盖 `.vtube.json`。

---

## 3. 可复用流水线完整命令（Windows PowerShell 5.1，`v1.5`）

```powershell
Set-Location 'D:\playground\Live2D'
$py = 'C:\Users\Yoru\.langcore-vts-kit\venv\Scripts\python.exe'

# 0) [可选] 动态拆层规划 + 局部特写像素预算与高清直拼
& $py pipeline/cli.py plan-layers   -c pipeline/configs/<char>.json --intent "半身/全身动作与发束拆分需求"
& $py pipeline/cli.py plan-layers   -c pipeline/configs/<char>.json --plan <plan.json>
& $py pipeline/cli.py detail-budget -c pipeline/configs/<char>.json --long-edges 2048 4096 8192 --tiles --target-edge 4096

# 1) 原料真透明 & Canvas Lock 校验 + v1.5 原色回填补色
& $py pipeline/cli.py verify-sheets -c pipeline/configs/<char>.json
& $py pipeline/cli.py fit-layers    -c pipeline/configs/<char>.json

# 2) 全量部件预检（含 5x 差异热力图 + Gate 2 平切口 + Gate 2b 重复头发 IoU 检测 + all_parts_atlas.png）
& $py pipeline/cli.py audit         -c pipeline/configs/<char>.json

# 3) 打包标准 RGBA 分层 .psd（--fit 打包原色回填版）-> 【暂停！交付 all_parts_atlas.png、diff_5x_after.jpg 与 .psd 等用户签收】
& $py pipeline/cli.py pack-psd      -c pipeline/configs/<char>.json --fit

# 4) 用户确认 PSD 无误后：自动绑骨（保留 3.8.2 原生头转 XY）+ v1.5 商模精修（多帘头发重力/3.8.2丝绸物理 + 单眉/眨眼/去牙/8px溢色）
& $py pipeline/cli.py rig-base      -c pipeline/configs/<char>.json
& $py pipeline/cli.py polish        -c pipeline/configs/<char>.json --hair-mode v1.5

# 5) 数值 QA 门禁 + 多角度真实 .moc3 渲染核验（人工审图 + VTS 实战面捕）
& $py pipeline/cli.py qa            -c pipeline/configs/<char>.json
& $py pipeline/cli.py render        -c pipeline/configs/<char>.json --single

# 6) 固化安全限幅 + 打包 .zip + SHA-256 同步至独立 VTS 槽位
& $py pipeline/cli.py release       -c pipeline/configs/<char>.json --version v1.0 --apply-clamps --install
```
