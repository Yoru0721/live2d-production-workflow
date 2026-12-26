import fs from 'node:fs';
import { pathToFileURL } from 'node:url';

const [coreLoadPath, coreJs, modelDir, outPath, specJson] = process.argv.slice(2);
const { loadModel } = await import(pathToFileURL(coreLoadPath).href);
const spec = JSON.parse(specJson);

const m = await loadModel(coreJs, modelDir);
const d = m.model.drawables;
const p = m.model.parameters;
const pids = Object.fromEntries(p.ids.map((id, i) => [id, i]));
const hostIdx = d.ids.indexOf(spec.host_mesh);
const accIdx = d.ids.indexOf(spec.accessory_mesh);
if (hostIdx < 0 || accIdx < 0) throw new Error(`Mesh missing: host=${hostIdx} acc=${accIdx}`);

p.values.set(p.defaultValues);
m.model.update();
const hv0 = Array.from(d.vertexPositions[hostIdx]);
const htri = Array.from(d.indices[hostIdx]);
const av0 = Array.from(d.vertexPositions[accIdx]);

let ax0 = 1e9, ax1 = -1e9, ay0 = 1e9, ay1 = -1e9;
for (let j = 0; j < av0.length; j += 2) {
  if (av0[j] < ax0) ax0 = av0[j];
  if (av0[j] > ax1) ax1 = av0[j];
  if (av0[j + 1] < ay0) ay0 = av0[j + 1];
  if (av0[j + 1] > ay1) ay1 = av0[j + 1];
}
const aw = Math.max(1e-6, ax1 - ax0);
const ah = Math.max(1e-6, ay1 - ay0);

const nAcc = av0.length / 2;
const restPts = Array.from({ length: nAcc }, (_, i) => [av0[2 * i], -av0[2 * i + 1]]);
const spanOf = (pts, axis) => {
  let lo = 1e9, hi = -1e9;
  for (const pt of pts) {
    if (pt[axis] < lo) lo = pt[axis];
    if (pt[axis] > hi) hi = pt[axis];
  }
  return Math.max(1e-6, hi - lo);
};

const binds = [];
for (let i = 0; i < nAcc; i++) {
  const px = av0[2 * i], py = av0[2 * i + 1];
  let best = null, bestErr = 1e9;
  for (let t = 0; t < htri.length; t += 3) {
    const a = htri[t], b = htri[t + 1], c = htri[t + 2];
    const x1 = hv0[2 * a], y1 = hv0[2 * a + 1];
    const x2 = hv0[2 * b], y2 = hv0[2 * b + 1];
    const x3 = hv0[2 * c], y3 = hv0[2 * c + 1];
    const det = (y2 - y3) * (x1 - x3) + (x3 - x2) * (y1 - y3);
    if (Math.abs(det) < 1e-12) continue;
    const w1 = ((y2 - y3) * (px - x3) + (x3 - x2) * (py - y3)) / det;
    const w2 = ((y3 - y1) * (px - x3) + (x1 - x3) * (py - y3)) / det;
    const w3 = 1 - w1 - w2;
    const err = Math.max(0, -w1) + Math.max(0, -w2) + Math.max(0, -w3);
    if (err < bestErr) { bestErr = err; best = { a, b, c, w1, w2, w3 }; if (err === 0) break; }
  }
  binds.push(best);
}

const xKeys = spec.x_keys || [-45, -30, 0, 30, 45];
const yKeys = spec.y_keys || [-30, 0, 30];
const edits = [];

for (const ax of xKeys) {
  for (const ay of yKeys) {
    if (ax === 0 && ay === 0) continue;
    p.values.set(p.defaultValues);
    if ('ParamAngleX' in pids) p.values[pids['ParamAngleX']] = ax;
    if ('ParamAngleY' in pids) p.values[pids['ParamAngleY']] = ay;
    m.model.update();
    const hv1 = d.vertexPositions[hostIdx];
    const av1 = d.vertexPositions[accIdx];
    const shifts = [];
    for (let i = 0; i < nAcc; i++) {
      const bd = binds[i];
      const tx = bd.w1 * hv1[2 * bd.a] + bd.w2 * hv1[2 * bd.b] + bd.w3 * hv1[2 * bd.c];
      const ty = bd.w1 * hv1[2 * bd.a + 1] + bd.w2 * hv1[2 * bd.b + 1] + bd.w3 * hv1[2 * bd.c + 1];
      shifts.push([tx - av1[2 * i], -(ty - av1[2 * i + 1])]);
    }
    // PSD2Live accepts 16 ops per change and re-normalizes each change against the updated bounds!
    const pts = restPts.map(pt => [pt[0], pt[1]]);
    for (let i = 0; i < nAcc; i += 16) {
      const sx = spanOf(pts, 0);
      const sy = spanOf(pts, 1);
      const ops = [];
      for (let k = i; k < Math.min(i + 16, nAcc); k++) {
        const [dx, dy] = shifts[k];
        pts[k][0] += dx;
        pts[k][1] += dy;
        ops.push({ type: 'translate', delta: [+(dx / sx).toFixed(6), +(dy / sy).toFixed(6)], selection: { indices: [k] } });
      }
      edits.push({ target: `mesh:${spec.accessory_mesh}`, key: { ParamAngleX: ax, ParamAngleY: ay }, operations: ops });
    }
  }
}
fs.writeFileSync(outPath, JSON.stringify(edits, null, 2));
console.log(`ATTACH_SYNC_KEYS: ${edits.length} change batches for ${nAcc} vertices`);
