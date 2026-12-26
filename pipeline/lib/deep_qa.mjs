import { pathToFileURL } from 'node:url';

const [coreLoadPath, coreJs, modelDir, cfgJson] = process.argv.slice(2);
const { loadModel } = await import(pathToFileURL(coreLoadPath).href);
const qaCfg = JSON.parse(cfgJson);

const m = await loadModel(coreJs, modelDir);
const d = m.model.drawables;
const p = m.model.parameters;
const pids = Object.fromEntries(p.ids.map((id, i) => [id, i]));
const ppu = qaCfg.ppu || 1728;
const halfW = (qaCfg.canvas_w || 1728) / 2;
const yOff = qaCfg.y_offset ?? 283;

function countFlips(meshId, pm) {
  p.values.set(p.defaultValues);
  m.model.update();
  const idx = d.ids.indexOf(meshId);
  if (idx < 0) return -1;
  const v0 = Array.from(d.vertexPositions[idx]);
  const tri = d.indices[idx];
  const s0 = [];
  for (let t = 0; t < tri.length; t += 3) {
    const a = tri[t] * 2, b = tri[t + 1] * 2, c = tri[t + 2] * 2;
    s0.push((v0[b] - v0[a]) * (v0[c + 1] - v0[a + 1]) - (v0[b + 1] - v0[a + 1]) * (v0[c] - v0[a]));
  }
  for (const [k, v] of Object.entries(pm)) if (k in pids) p.values[pids[k]] = v;
  m.model.update();
  const v1 = d.vertexPositions[idx];
  let flips = 0;
  for (let t = 0, k = 0; t < tri.length; t += 3, k++) {
    const a = tri[t] * 2, b = tri[t + 1] * 2, c = tri[t + 2] * 2;
    const area = (v1[b] - v1[a]) * (v1[c + 1] - v1[a + 1]) - (v1[b + 1] - v1[a + 1]) * (v1[c] - v1[a]);
    if (s0[k] * area < -1e-10) flips++;
  }
  return flips;
}

function spineMetrics(meshId, pm) {
  p.values.set(p.defaultValues);
  m.model.update();
  const idx = d.ids.indexOf(meshId);
  if (idx < 0) return { missing: true };
  const v0 = Array.from(d.vertexPositions[idx]);
  for (const [k, v] of Object.entries(pm)) if (k in pids) p.values[pids[k]] = v;
  m.model.update();
  const v1 = d.vertexPositions[idx];
  // Use the mesh's median X as fixed spine reference & locally fit dx(x,y) = c + ax*(x-xRef) + ay*(y-yBin)
  // so rigid rotation of curved/flared hair wisps has 0.00px centroid-jitter bias while real bend kinks stand out cleanly.
  const xsAll = [];
  for (let j = 0; j < v0.length; j += 2) xsAll.push(v0[j] * ppu + halfW);
  xsAll.sort((a, b) => a - b);
  const xRef = xsAll[Math.floor(xsAll.length / 2)];
  const pts = [];
  for (let y = 300; y <= 850; y += 25) {
    const samp = [];
    for (let j = 0; j < v0.length; j += 2) {
      const px = v0[j] * ppu + halfW;
      const py = -v0[j + 1] * ppu + halfW + yOff;
      if (Math.abs(py - y) <= 18) samp.push([px - xRef, py - y, (v1[j] - v0[j]) * ppu]);
    }
    if (samp.length < 3) continue;
    // 3x3 normal equations for c + ax*u + ay*v ≈ z
    let s00 = 0, s01 = 0, s02 = 0, s11 = 0, s12 = 0, s22 = 0, b0 = 0, b1 = 0, b2 = 0;
    for (const [u, v, z] of samp) {
      s00 += 1; s01 += u; s02 += v; s11 += u * u; s12 += u * v; s22 += v * v;
      b0 += z; b1 += u * z; b2 += v * z;
    }
    // Slight ridge on slopes for collinear slices
    s11 += 1e-3; s22 += 1e-3;
    const det = s00 * (s11 * s22 - s12 * s12) - s01 * (s01 * s22 - s12 * s02) + s02 * (s01 * s12 - s11 * s02);
    const val = Math.abs(det) > 1e-6
      ? (b0 * (s11 * s22 - s12 * s12) - s01 * (b1 * s22 - s12 * b2) + s02 * (b1 * s12 - s11 * b2)) / det
      : b0 / s00;
    pts.push([y, +val.toFixed(2)]);
  }
  const d1 = [], d2 = [];
  for (let i = 1; i < pts.length; i++) d1.push(+(pts[i][1] - pts[i - 1][1]).toFixed(2));
  let signFlips = 0, maxAbsD2 = 0;
  for (let i = 1; i < d1.length; i++) {
    const val = +(d1[i] - d1[i - 1]).toFixed(2);
    d2.push(val);
    maxAbsD2 = Math.max(maxAbsD2, Math.abs(val));
    if (i > 1 && d2[i - 1] * d2[i - 2] < -0.15) signFlips++;
  }
  return { maxAbsD2: +maxAbsD2.toFixed(2), signFlips, tipDx: pts.length ? pts[pts.length - 1][1] : 0 };
}

function attachDrift(hostId, accId, poses) {
  p.values.set(p.defaultValues);
  m.model.update();
  const hi = d.ids.indexOf(hostId), ai = d.ids.indexOf(accId);
  if (hi < 0 || ai < 0) return { missing: true };
  const hv0 = Array.from(d.vertexPositions[hi]);
  const htri = Array.from(d.indices[hi]);
  const av0 = Array.from(d.vertexPositions[ai]);
  const nAcc = av0.length / 2;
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
  let worst = 0, worstPose = null;
  for (const pm of poses) {
    p.values.set(p.defaultValues);
    for (const [k, v] of Object.entries(pm)) if (k in pids) p.values[pids[k]] = v;
    m.model.update();
    const hv1 = d.vertexPositions[hi], av1 = d.vertexPositions[ai];
    for (let i = 0; i < nAcc; i++) {
      const bd = binds[i];
      const tx = bd.w1 * hv1[2 * bd.a] + bd.w2 * hv1[2 * bd.b] + bd.w3 * hv1[2 * bd.c];
      const ty = bd.w1 * hv1[2 * bd.a + 1] + bd.w2 * hv1[2 * bd.b + 1] + bd.w3 * hv1[2 * bd.c + 1];
      const err = Math.hypot((av1[2 * i] - tx) * ppu, (av1[2 * i + 1] - ty) * ppu);
      if (err > worst) { worst = err; worstPose = pm; }
    }
  }
  return { maxDriftPx: +worst.toFixed(3), worstPose };
}

const result = { hair: {}, attachments: {}, totalFlippedTriangles: 0 };
const extremePoses = [
  { ParamAngleX: -30 }, { ParamAngleX: 30 },
  { ParamAngleY: -22 }, { ParamAngleY: 20 },
  { ParamAngleZ: -20 }, { ParamAngleZ: 20 },
  { ParamAngleX: -26, ParamAngleZ: -18 }, { ParamAngleX: 26, ParamAngleZ: 18 },
  { ParamAngleX: -30, ParamAngleY: -22 }, { ParamAngleX: 30, ParamAngleY: 20 },
];

for (const meshId of (qaCfg.hair_meshes || [])) {
  const rec = {
    Z_pos18: spineMetrics(meshId, { ParamAngleZ: 18 }),
    Z_neg18: spineMetrics(meshId, { ParamAngleZ: -18 }),
    X_neg30: spineMetrics(meshId, { ParamAngleX: -30 }),
    X_pos30: spineMetrics(meshId, { ParamAngleX: 30 }),
    flips: 0,
  };
  for (const pm of extremePoses) {
    const fl = countFlips(meshId, pm);
    if (fl > 0) { rec.flips += fl; result.totalFlippedTriangles += fl; }
  }
  result.hair[meshId] = rec;
}

for (const att of (qaCfg.attachments || [])) {
  const key = `${att.accessory_mesh}->${att.host_mesh}`;
  result.attachments[key] = attachDrift(att.host_mesh, att.accessory_mesh, extremePoses);
}

console.log(JSON.stringify(result, null, 2));
