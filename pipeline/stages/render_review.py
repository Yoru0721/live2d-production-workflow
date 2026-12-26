"""Stage 4b: Self-contained Playwright + PixiJS Cubism 4 visual review renderer.

Supports 1-panel (single model), 2-panel (baseline vs candidate), or 3-panel side-by-side renders
with zero external HTML dependencies. Uses local Cubism Core + PixiJS vendor bundle.
"""
from __future__ import annotations

import base64
import http.server
import json
from pathlib import Path
import socketserver
import threading
from typing import Any

from playwright.sync_api import sync_playwright

from lib.p2l_bridge import vendor_dir

_REVIEW_HTML = r"""<!doctype html>
<meta charset="utf-8"><title>Live2D Pipeline Visual QA</title>
<script src="/vendor/live2dcubismcore.min.js"></script>
<script src="/vendor/pixi-6.5.10.min.js"></script>
<script src="/vendor/pixi-live2d-display-0.4.0.cubism4.min.js"></script>
<body><canvas id="frame"></canvas>
<script>
const params = new URLSearchParams(location.search);
const count = parseInt(params.get('n') || '2', 10);
const labels = JSON.parse(params.get('labels') || '[]');
const modelFiles = JSON.parse(params.get('files') || '[]');
const canvasW = parseFloat(params.get('cw') || '1728');
const panelW = 640, H = 928, W = panelW * count, totalH = 1080;
frame.width = W; frame.height = totalH;
const ctx = frame.getContext('2d', { alpha: false });
const colors = ['#c2c7dd', '#80e3cf', '#b4a7ff'];
const text = (s, x, y, size, c, b = 500) => {
  ctx.fillStyle = c; ctx.font = b + ' ' + size + 'px "Segoe UI","Microsoft YaHei",sans-serif'; ctx.fillText(s, x, y);
};
const app = new PIXI.Application({ width: panelW, height: H, backgroundAlpha: 0, antialias: true, autoStart: false, preserveDrawingBuffer: true, resolution: 1 });
app.stop();
let models = [];

function tick(a, physical) {
  for (const o of models) {
    const { p, core, physics } = o;
    p.values.set(p.defaultValues);
    for (const k in a) {
      const idx = o.ids[k];
      if (idx !== undefined) p.values[idx] = Math.max(p.minimumValues[idx], Math.min(p.maximumValues[idx], a[k]));
    }
    if (physical && physics) physics.evaluate(core, 1 / 60);
    core.update();
  }
}

window.still = (a, title, width = 620, top = 75) => {
  tick(a, false);
  ctx.fillStyle = '#171926'; ctx.fillRect(0, 0, W, totalH);
  for (const [i, o] of models.entries()) {
    const x = panelW * i, r = panelW / width;
    for (const [j, other] of models.entries()) other.m.visible = (j === i);
    o.m.scale.set(r * canvasW / o.m.width0);
    o.m.x = panelW * 0.5 - (canvasW * 0.5) * r;
    o.m.y = -r * top;
    const g = ctx.createLinearGradient(0, 84, 0, 84 + H);
    g.addColorStop(0, '#e6e6f0'); g.addColorStop(1, '#c7cbdc');
    ctx.fillStyle = g; ctx.fillRect(x, 84, panelW, H);
    ctx.fillStyle = colors[i % colors.length]; ctx.fillRect(x + 28, 27, 6, 31);
    text(labels[i] || ('Model ' + (i + 1)), x + 50, 54, 26, colors[i % colors.length], 600);
    app.renderer.render(app.stage);
    ctx.drawImage(app.view, 0, 0, panelW, H, x, 84, panelW, H);
  }
  ctx.fillStyle = '#262536';
  for (let i = 1; i < count; i++) ctx.fillRect(panelW * i - 1, 84, 2, H);
  text('LIVE2D PIPELINE QA', 28, 1055, 18, '#b7b8ce', 600);
  const meta = `X ${(a.ParamAngleX || 0).toFixed(1)}  Y ${(a.ParamAngleY || 0).toFixed(1)}  Z ${(a.ParamAngleZ || 0).toFixed(1)}`;
  if (count === 1) {
    text(title, 28, 1028, 20, '#f9f9ff', 600);
    text(meta, W - 265, 1055, 18, '#e2e4f4');
  } else {
    text(title, 260, 1056, 22, '#f9f9ff', 600);
    text(meta, W - 340, 1055, 20, '#e2e4f4');
  }
  return frame.toDataURL('image/png').split(',')[1];
};

;(async () => {
  for (let i = 0; i < count; i++) {
    const m = await PIXI.live2d.Live2DModel.from(`/m${i}/${modelFiles[i]}`, { autoInteract: false, autoUpdate: false });
    app.stage.addChild(m);
    m.width0 = m.width;
    const { coreModel: core, physics } = m.internalModel;
    const p = core._model.parameters;
    const ids = Object.fromEntries(p.ids.map((k, j) => [k, j]));
    models.push({ m, core, p, ids, physics });
  }
  for (let i = 0; i < 60; i++) tick({}, true);
  window.done = true;
})().catch(e => { window.err = String(e.stack || e); });
</script>
"""

DEFAULT_POSES = [
    {"name": "neutral", "params": {}, "width": 580, "top": 75},
    {"name": "X_neg30", "params": {"ParamAngleX": -30}, "width": 520, "top": 80},
    {"name": "X_pos30", "params": {"ParamAngleX": 30}, "width": 520, "top": 80},
    {"name": "Y_neg22", "params": {"ParamAngleY": -22}, "width": 540, "top": 80},
    {"name": "Y_pos20", "params": {"ParamAngleY": 20}, "width": 540, "top": 80},
    {"name": "Z_neg20_smile", "params": {"ParamAngleZ": -20, "ParamEyeLOpen": 0, "ParamEyeROpen": 0, "ParamEyeLSmile": 1, "ParamEyeRSmile": 1}, "width": 660, "top": 85},
    {"name": "Z_pos20_smile", "params": {"ParamAngleZ": 20, "ParamEyeLOpen": 0, "ParamEyeROpen": 0, "ParamEyeLSmile": 1, "ParamEyeRSmile": 1}, "width": 660, "top": 85},
    {"name": "eye_look_DL", "params": {"ParamEyeBallX": -1.0, "ParamEyeBallY": -0.6}, "width": 320, "top": 240},
    {"name": "eye_look_UR", "params": {"ParamEyeBallX": 1.0, "ParamEyeBallY": 0.7}, "width": 320, "top": 240},
    {"name": "eye_half_blink", "params": {"ParamEyeLOpen": 0.45, "ParamEyeROpen": 0.45, "ParamEyeBallX": -0.4}, "width": 320, "top": 240},
    {"name": "zoom_collar", "params": {}, "width": 380, "top": 400},
]


def run(cfg: dict[str, Any], model_dirs: list[tuple[str, Path]] | None = None) -> Path:
    out_dir = Path(cfg["paths"]["output_dir"]) / "review"
    out_dir.mkdir(parents=True, exist_ok=True)
    v_dir = vendor_dir(cfg)
    cw = int(cfg.get("canvas", {}).get("width", 1728))

    if model_dirs is None:
        panels: list[tuple[str, Path]] = []
        base_dir = cfg["paths"].get("baseline_model_dir")
        if base_dir and Path(base_dir).exists():
            panels.append((cfg.get("baseline_label", "Baseline"), Path(base_dir).resolve()))
        panels.append((cfg.get("model_label", cfg["character_id"]), Path(cfg["paths"]["model_dir"]).resolve()))
    else:
        panels = [(lbl, Path(p).resolve()) for lbl, p in model_dirs]

    routes = {"/vendor/": v_dir}
    model_files = []
    labels = []
    for idx, (lbl, mdir) in enumerate(panels):
        m3 = next(mdir.glob("*.model3.json"))
        routes[f"/m{idx}/"] = mdir
        model_files.append(m3.name)
        labels.append(lbl)

    class Handler(http.server.SimpleHTTPRequestHandler):
        def do_GET(self):
            p = self.path.split("?", 1)[0]
            if p == "/review.html":
                body = _REVIEW_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            super().do_GET()

        def translate_path(self, path):
            p = path.split("?", 1)[0]
            for pref, base in routes.items():
                if p.startswith(pref):
                    return str(base / p[len(pref):])
            return str(out_dir / p.lstrip("/"))

        def log_message(self, *a):
            pass

    httpd = socketserver.TCPServer(("127.0.0.1", 0), Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    poses = cfg.get("review_poses") or DEFAULT_POSES
    from urllib.parse import urlencode
    qs = urlencode({"n": len(panels), "labels": json.dumps(labels), "files": json.dumps(model_files), "cw": cw})
    url = f"http://127.0.0.1:{port}/review.html?{qs}"

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True, args=["--use-gl=angle", "--enable-webgl"])
            page = browser.new_page(viewport={"width": 640 * len(panels), "height": 1080})
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_function("() => window.done || window.err", timeout=30000)
            err = page.evaluate("() => window.err")
            if err:
                raise RuntimeError(f"Review renderer error: {err}")
            for pose in poses:
                b64 = page.evaluate(
                    "([pm, title, w, tp]) => window.still(pm, title, w, tp)",
                    [pose.get("params", {}), f"{cfg['character_id']} · {pose['name']}", pose.get("width", 600), pose.get("top", 75)],
                )
                (out_dir / f"{pose['name']}.png").write_bytes(base64.b64decode(b64))
            browser.close()
    finally:
        httpd.shutdown()

    print(f"RENDER_REVIEW PASS: {len(poses)} stills ({len(panels)}-panel) -> {out_dir}", flush=True)
    return out_dir
