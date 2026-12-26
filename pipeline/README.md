# Live2D -> VTube Studio Reusable Pipeline (`v1.5`)

脱离语核 Studio（LangCore Studio）、以标准分层 `.psd` 为中枢、**沿用 PSD2Live 3.8.2 原生 9×5 头部 XY 转头**的可复用 Live2D 生产流水线（`v1.5` 新增：动态拆层规划 `plan-layers`、局部特写精绘与高清直拼 `detail-budget`、原色回填补色 `fit-layers` + 5× 差异热力图、以及多帘后发与 3.8.2 校准丝绸物理 `polish --hair-mode v1.5`）。

> **不锁死单一拆图模型**：支持 Nano Banana 3、Astra / GPT Image 或手绘透明素材，统一由 `verify-sheets` + `fit-layers` + 5× 差异热力图 + 人工签收客观把关。

## 架构概览

```text
人设图 -> master_front.png
   ├─> [0a] cli.py plan-layers   [v1.5] 动态拆层规划（生成 instructions.txt -> 无拉伸补边局部裁片 crops/ & requests.json -> --unpack 回填坐标）
   ├─> [0b] cli.py detail-budget [v1.5] 局部特写像素预算（2K/4K/8K 采样余量评估）+ `--tiles` 直接单次采样高清回拼（不经低清中转）
   ├─> [1]  cli.py verify-sheets 原料真透明 / 无假棋盘格 / Canvas Lock 校验
   ├─> [2]  cli.py fit-layers    [v1.5] 由前向后整像素对齐 + 3x3 内部安全原色回填补色 + 前后 5x 差异热力图
   ├─> [3]  cli.py audit         资产预检（5x 静止回拼差异热力图 + 分层 MAE / Gate 2 平切口 / Gate 2b 重复头发 IoU / 全量图鉴）
   ├─> [4]  cli.py pack-psd      散装 RGBA PNG（可选 `--fit`）打包为标准 8-bit RGBA 分层 .psd -> 【人工签收闸口】
   ├─> [5]  cli.py rig-base      PSD2Live 3.8.2 导入 .psd -> 语义打标 -> 自动绑骨 & 烘焙（保留端正的原生 9x5 头部 XY）
   ├─> [6]  cli.py polish        [v1.5] 一键商模精修：
   │                               • 沿用 PSD2Live 3.8.2 原生 9x5 头部 XY 转头（绝不强行覆盖歪轴）
   │                               • 多帘头发动态（`--hair-mode v1.5`）：支持 `back_strand_L/R`、`twintail_L/R`、`ahoge` 与自定义发束；
   │                                 9 键 `Z×BodyZ` 积分重力（贴脸防穿脸延迟 + 颈后防露缝）+ 3.8.2 实机校准丝绸物理（发根零脱节 + 同号 S 弯）
   │                               • 全套 VTS 避坑（单眉 / 下眼睑两步法防穿瞳与空眼眶 / 3-pass 并集网格发饰同步 / 8px 实像素溢色 / 安全限幅）
   ├─> [7]  cli.py qa            五道数值门禁（图集溢色 / core / toggle / 曲率与 0 翻面 / 发饰漂移）
   ├─> [8]  cli.py render        内置 Playwright + Cubism 4 多角度对比渲染（供人工核验）
   └─> [9]  cli.py release       固化 VTS 安全限幅 + Diff 预算校验 + CRC 打包 + SHA-256 同步独立 VTS 槽位
```

## 常用命令（跨平台 Python）

> 先在配置文件 `paths` 或环境变量 `PSD2LIVE_TOOLS_ROOT` / `VTS_KIT_LIB` / `VTS_MODELS_DIR` 中指定外部工具路径，详见仓库根目录 `README.md`。

```bash
# 0) [可选] 动态拆层规划 + 局部特写像素预算与高清直拼
python pipeline/cli.py plan-layers   -c pipeline/configs/<char>.json --intent "半身直播，眨眼说话自然转头，长发多帘飘动"
python pipeline/cli.py plan-layers   -c pipeline/configs/<char>.json --plan <plan.json>
python pipeline/cli.py detail-budget -c pipeline/configs/<char>.json --long-edges 2048 4096 8192 --tiles --target-edge 4096

# 1) 原料校验 + 原色回填补色 + 资产预检（生成 5x 差异热力图与 all_parts_atlas.png）
python pipeline/cli.py verify-sheets -c pipeline/configs/<char>.json
python pipeline/cli.py fit-layers    -c pipeline/configs/<char>.json
python pipeline/cli.py audit         -c pipeline/configs/<char>.json

# 2) 打包标准分层 .psd（加 --fit 启用非破坏性原色回填）-> 【人工签收后再绑骨！】
python pipeline/cli.py pack-psd      -c pipeline/configs/<char>.json --fit

# 3) 自动绑骨（保留 3.8.2 原生头转 XY）+ v1.5 商模精修（多帘头发重力 + 3.8.2 丝绸物理 + VTS 避坑）
python pipeline/cli.py rig-base      -c pipeline/configs/<char>.json
python pipeline/cli.py polish        -c pipeline/configs/<char>.json --hair-mode v1.5

# 4) 数值 QA + 多角度视觉渲染（人工 + VTS 实战验收）
python pipeline/cli.py qa            -c pipeline/configs/<char>.json
python pipeline/cli.py render        -c pipeline/configs/<char>.json --single

# 5) 打包交付（加 --install 同步至独立 VTube Studio 槽位，加 --apply-clamps 写入安全限幅）
python pipeline/cli.py release       -c pipeline/configs/<char>.json --version v1.0 --apply-clamps --install
```
