// Car comparison with driver adjustment and 95 % confidence intervals.
//
// Race pace: median clean stint lap for every driver, weather and car with at least MIN_LAPS laps.
// Model: median[d,w,c] = level[d,w] + effect[c], effect[baseline] = 0. The level is separate for each weather,
// so cars are only ever compared inside one weather and a fast weather never helps a car.
// Errors (generalized least squares): lap scatter SE² = (1.2533 · σ)² / n, plus how a car suits a driver.
// Suitability varies by about FIT_SD = 0.5 s: FIT_SHARED of it follows the driver and car into every weather,
// FIT_WX is specific to one weather. Therefore one driver in two weathers does not count as two drivers.
// The overall scale is estimated from the data (χ²) but blended with that prior, worth PRIOR_DOF observations:
// with little data the interval stays steady, with more data the measured disagreement takes over.
// Hotlap: best lap, same structure, but the interval comes from residual scatter only.
// No manual threshold: a car is faster or slower only when its whole 95 % interval is on one side of zero.
const MIN_LAPS = 3, FIT_SHARED = 0.4, FIT_WX = 0.3, PRIOR_DOF = 4;
function median(a) { if (!a.length) return null; const s = [...a].sort((x, y) => x - y), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; }
function mean(a) { return a.length ? a.reduce((x, y) => x + y, 0) / a.length : null; }
function sd(a) { if (a.length < 2) return null; const m = mean(a); return Math.sqrt(a.reduce((s, x) => s + (x - m) ** 2, 0) / (a.length - 1)); }
function rsd(a) { const m = median(a); return 1.4826 * median(a.map(x => Math.abs(x - m))); }
const T975 = [null, 12.71, 4.30, 3.18, 2.78, 2.57, 2.45, 2.36, 2.31, 2.26, 2.23, 2.20, 2.18, 2.16, 2.14, 2.13, 2.12, 2.11, 2.10, 2.09, 2.09];
const tq = dof => dof <= 0 ? null : dof < T975.length ? T975[dof] : dof < 30 ? 2.05 : 1.96;

function invert(M) {
  const n = M.length, A = M.map((r, i) => [...r, ...r.map((_, j) => +(i === j))]);
  for (let c = 0; c < n; c++) {
    let p = c; for (let r = c + 1; r < n; r++) if (Math.abs(A[r][c]) > Math.abs(A[p][c])) p = r;
    if (Math.abs(A[p][c]) < 1e-12) return null;
    [A[c], A[p]] = [A[p], A[c]];
    const d = A[c][c]; for (let j = 0; j < 2 * n; j++) A[c][j] /= d;
    for (let r = 0; r < n; r++) if (r !== c) { const f = A[r][c]; if (f) for (let j = 0; j < 2 * n; j++) A[r][j] -= f * A[c][j]; }
  }
  return A.map(r => r.slice(n));
}

// cells: [{d, w, c, y, se}] -> effects with SE and t, or null if the baseline has no data.
// Vf(x, z) gives the error covariance of two cells. L holds the weights that turn y into the estimates.
const gk = x => x.d + '\u0001' + x.w;
function fit(cells, base, Vf, residualOnly) {
  const linked = new Set([base]), lg = new Set(); let grew = true;
  while (grew) { grew = false; for (const x of cells) { const k = gk(x); if (linked.has(x.c) && !lg.has(k)) { lg.add(k); grew = true; } if (lg.has(k) && !linked.has(x.c)) { linked.add(x.c); grew = true; } } }
  const cl = cells.filter(x => linked.has(x.c));
  if (!cl.some(x => x.c === base)) return null;
  const G = [...new Set(cl.map(gk))], C = [...new Set(cl.map(x => x.c))].filter(c => c !== base), p = G.length + C.length, n = cl.length;
  const V = cl.map(x => cl.map(z => Vf(x, z))), Vi = invert(V); if (!Vi) return null;
  const cols = cl.map(x => [G.indexOf(gk(x)), x.c === base ? -1 : G.length + C.indexOf(x.c)].filter(i => i >= 0));
  const XV = Array.from({ length: p }, () => Array(n).fill(0)); // XᵀV⁻¹
  cols.forEach((k, r) => { for (const i of k) for (let q = 0; q < n; q++) XV[i][q] += Vi[r][q]; });
  const M = XV.map(row => { const o = Array(p).fill(0); cols.forEach((k, q) => { for (const j of k) o[j] += row[q]; }); return o; });
  const inv = invert(M); if (!inv) return null;
  const L = inv.map(r => cl.map((_, q) => r.reduce((s, a, i) => s + a * XV[i][q], 0)));
  const beta = L.map(r => r.reduce((s, a, q) => s + a * cl[q].y, 0));
  const a = {}, b = { [base]: 0 }; G.forEach((d, i) => a[d] = beta[i]); C.forEach((c, j) => b[c] = beta[G.length + j]);
  const e = cl.map((x, q) => x.y - cols[q].reduce((s, i) => s + beta[i], 0));
  const chi2 = e.reduce((s, x, i) => s + x * Vi[i].reduce((q, v, j) => q + v * e[j], 0), 0), dof = n - p;
  const scale = residualOnly ? (dof > 0 ? chi2 / dof : null) : (PRIOR_DOF + chi2) / (PRIOR_DOF + dof), t = tq(residualOnly ? dof : PRIOR_DOF + dof);
  const se = { [base]: 0 }; C.forEach((c, j) => se[c] = scale == null ? null : Math.sqrt(inv[G.length + j][G.length + j] * scale));
  // one entry per driver: mean over the weathers in which the driver drove both cars
  const pairs = c => { if (c === base) return []; const by = {}; for (const x of cl) if (x.c === c) { const y = cl.find(y => y.c === base && gk(y) === gk(x)); if (y) (by[x.d] = by[x.d] || []).push(x.y - y.y); } return Object.entries(by).map(([d, v]) => ({ d, delta: mean(v) })); };
  const weights = c => { const j = C.indexOf(c); return new Map(j < 0 ? [] : cl.map((x, q) => [x, L[G.length + j][q]])); };
  return { a, b, se, t, dof, pairs, linked, chi2, weights };
}
const paceV = (x, z) => (x === z ? x.se ** 2 + FIT_WX ** 2 : 0) + (x.d === z.d && x.c === z.c ? FIT_SHARED ** 2 : 0);
const hotV = (x, z) => (x === z ? 0.36 : 0) + (x.d === z.d && x.c === z.c ? 0.64 : 0);

// Does the gap to the baseline differ between two weathers? The difference of the two single-weather estimates,
// with their joint error: what suits a driver in both weathers cancels out.
function weatherChange(cells, base, c, w1, w2) {
  const F1 = fit(cells.filter(x => x.w === w1), base, paceV), F2 = fit(cells.filter(x => x.w === w2), base, paceV);
  if (!F1 || !F2 || !F1.linked.has(c) || !F2.linked.has(c) || c === base) return null;
  const lin = [...[...F2.weights(c)], ...[...F1.weights(c)].map(([x, v]) => [x, -v])];
  let v = 0; for (const [x, p] of lin) for (const [z, q] of lin) v += p * q * paceV(x, z);
  const dof = PRIOR_DOF + F1.dof + F2.dof, scale = (PRIOR_DOF + F1.chi2 + F2.chi2) / dof, ci = tq(dof) * Math.sqrt(v * scale);
  const delta = F2.b[c] - F1.b[c], n = Math.min(F1.pairs(c).length, F2.pairs(c).length);
  return { delta, ci, n, verdict: n < 2 ? 'Tarvitaan kaksi kuskia molemmissa keleissä' : delta + ci < 0 ? 'Suhteessa nopeampi illalla' : delta - ci > 0 ? 'Suhteessa hitaampi illalla' : 'Ei mitattavaa muutosta' };
}

function verdictOf(delta, ci, nPairs) {
  if (delta == null) return 'Ei vertailukelpoinen: kukaan ei ole ajanut sekä tätä että vertailuautoa';
  if (ci == null) return 'Liian vähän dataa luotettavuuden arvioon';
  if (nPairs < 2) return delta + ci < 0 ? 'Suuntaa antavasti nopeampi, tarvitaan toinen kuski' : delta - ci > 0 ? 'Suuntaa antavasti hitaampi, tarvitaan toinen kuski' : 'Ei mitattavaa eroa, tarvitaan toinen kuski';
  return delta + ci < 0 ? 'Nopeampi' : delta - ci > 0 ? 'Hitaampi' : 'Ei mitattavaa eroa';
}

function analyse(sessions, opt) {
  const wx = s => s.w || 'ip', all = sessions.filter(s => s.on !== false);
  const S = opt.view ? all.filter(s => wx(s) === opt.view) : all;
  const ST = S.filter(s => s.kind !== 'hot'), HT = S.filter(s => s.kind === 'hot');
  const cars = [...new Set(S.map(s => s.car))];
  const drivers = [...new Set(S.map(s => s.driver))];
  const base = cars.includes(opt.baseline) ? opt.baseline : (cars.find(c => /aston/i.test(c)) || cars[0]);

  // race pace cells
  const cell = {};
  for (const s of ST) for (const l of s.laps) if (!l.pit) {
    const k = s.driver + '\u0001' + wx(s) + '\u0001' + s.car;
    (cell[k] = cell[k] || { d: s.driver, w: wx(s), c: s.car, t: [] }).t.push(l.time);
  }
  const cells = Object.values(cell).filter(x => x.t.length >= MIN_LAPS);
  let num = 0, den = 0; for (const x of cells) { const s = rsd(x.t); num += (x.t.length - 1) * s * s; den += x.t.length - 1; }
  const sigma = opt.sigma || (den && num > 0 ? Math.sqrt(num / den) : 1);
  for (const x of cells) { x.y = median(x.t); x.n = x.t.length; x.se = 1.2533 * sigma / Math.sqrt(x.n); }
  const F = fit(cells, base, paceV);
  const a = F ? F.a : {};

  // hotlap cells
  const hcell = {};
  for (const s of HT) for (const l of s.laps) if (!l.pit) {
    const k = s.driver + '\u0001' + wx(s) + '\u0001' + s.car;
    const x = hcell[k] = hcell[k] || { d: s.driver, w: wx(s), c: s.car, y: Infinity };
    x.y = Math.min(x.y, l.time);
  }
  const hcells = Object.values(hcell);
  const H = fit(hcells, base, hotV, true);

  const lev = s => a[s.driver + '\u0001' + wx(s)];
  const hasCell = s => lev(s) != null && cells.some(x => x.d === s.driver && x.w === wx(s) && x.c === s.car);
  const adjLaps = c => { const out = []; for (const s of ST) if (s.car === c && hasCell(s)) for (const l of s.laps) if (!l.pit) out.push(l.time - lev(s)); return out; };
  const baseMed = median(cells.filter(x => x.c === base).flatMap(x => x.t)) || 495;
  const lapsPer24h = 86400 / baseMed;
  const rows = cars.map(c => {
    const raw = [], fuel = [], tank = [];
    for (const s of ST) if (s.car === c) { const tk = s.tankEff ?? s.tankL; if (tk) tank.push(tk); for (const l of s.laps) if (!l.pit) { raw.push(l.time); if (l.fuel > 0) fuel.push(l.fuel); } }
    const slopes = []; // pace change within a stint: median of pairwise slopes, so a single off does not move it
    for (const s of ST) if (s.car === c) {
      const by = {}; for (const l of s.laps) if (!l.pit) (by[l.stint] = by[l.stint] || []).push(l);
      for (const k in by) { const L = by[k]; if (L.length < 3) continue; for (let i = 0; i < L.length; i++) for (let j = i + 1; j < L.length; j++) slopes.push((L[j].time - L[i].time) / (L[j].stintLap - L[i].stintLap)); }
    }
    const has = cells.some(x => x.c === c);
    const delta = F && has && F.linked.has(c) ? F.b[c] : null;
    const ci = delta != null && F.se[c] != null ? F.t * F.se[c] : null;
    const pairs = F ? F.pairs(c) : [];
    const hc = hcells.filter(x => x.c === c);
    const hotDelta = H && hc.length && H.linked.has(c) ? H.b[c] : null;
    const hotCi = hotDelta != null && H.se[c] != null && H.t != null ? H.t * H.se[c] : null;
    const hotPairs = H ? H.pairs(c) : [];
    const fm = median(fuel), tk = median(tank);
    const isBase = c === base;
    return {
      car: c, isBase, laps: raw.length, drivers: [...new Set(cells.filter(x => x.c === c).map(x => x.d))],
      rawMedian: median(raw), best: raw.length ? Math.min(...raw) : null, sd: sd(adjLaps(c)),
      fuel: fm, tank: tk, tankLaps: fm && tk ? tk / fm : null, deg: median(slopes),
      delta, ci, pairs, per24h: delta != null ? delta * lapsPer24h / 60 : null,
      verdict: isBase ? 'Vertailuauto' : !has ? 'Ei stinttiä vielä' : verdictOf(delta, ci, pairs.length),
      adj: adjLaps(c),
      hot: hc.length ? Math.min(...hc.map(x => x.y)) : null, hotDelta, hotCi, hotPairs,
      hotVerdict: isBase || !hc.length ? null : hotDelta == null ? 'Ei vertailukelpoinen' : hotCi == null ? 'Liian vähän dataa luotettavuuden arvioon' : hotDelta + hotCi < 0 ? 'Nopeampi' : hotDelta - hotCi > 0 ? 'Hitaampi' : 'Ei mitattavaa eroa'
    };
  });
  rows.sort((x, y) => (x.isBase ? -1 : y.isBase ? 1 : (x.delta ?? x.hotDelta ?? 1e9) - (y.delta ?? y.hotDelta ?? 1e9)));
  const ws = ['ip', 'ilta'].filter(w => S.some(s => wx(s) === w));
  const groups = drivers.flatMap(d => ws.filter(w => S.some(s => s.driver === d && wx(s) === w)).map(w => ({ d, w })));
  const matrix = groups.map(({ d, w }) => ({ d, w, cells: Object.fromEntries(cars.map(c => { const k = d + '\u0001' + w + '\u0001' + c, x = cell[k], h = hcell[k]; return [c, x || h ? { m: x ? median(x.t) : null, n: x ? x.t.length : 0, ok: !!x && x.t.length >= MIN_LAPS, hot: h ? h.y : null } : null]; })) }));
  // both weathers side by side
  let weather = null;
  if (ws.length === 2) {
    const one = Object.fromEntries(ws.map(w => [w, analyse(all, { baseline: base, view: w, sigma })]));
    weather = rows.map(r => ({ car: r.car, isBase: r.isBase, change: weatherChange(cells, base, r.car, 'ip', 'ilta'), ...Object.fromEntries(ws.map(w => { const q = one[w].base === base && one[w].rows.find(x => x.car === r.car); return [w, q ? { delta: q.delta, ci: q.ci, verdict: q.verdict, med: q.rawMedian, n: q.pairs.length } : null]; })) }));
  }
  const baseAdj = median(adjLaps(base)) || 0;
  const curves = cars.map(c => { const by = {}; for (const s of ST) if (s.car === c && hasCell(s)) for (const l of s.laps) if (!l.pit && l.stintLap) (by[l.stintLap] = by[l.stintLap] || []).push(l.time - lev(s) - baseAdj); return { car: c, pts: Object.keys(by).map(Number).sort((x, y) => x - y).map(k => [k, median(by[k]), by[k].length]) }; });
  // top speeds: never mixed across weathers (wind), wings or run types; median over laps
  const sp = {};
  for (const s of S) for (const l of s.laps) if (!l.pit && l.v > 0) {
    const k = [wx(s), s.car, s.wing || ''].join('\u0001'), x = sp[k] = sp[k] || { w: wx(s), c: s.car, wing: s.wing || null, stint: { v: [], vs: [] }, hot: { v: [], vs: [] }, runs: new Set(), drivers: new Set() };
    const q = x[s.kind === 'hot' ? 'hot' : 'stint']; q.v.push(l.v); if (l.vs > 0) q.vs.push(l.vs); x.runs.add(s); x.drivers.add(s.driver);
  }
  const med2 = q => ({ v: median(q.v), vs: median(q.vs), n: q.v.length });
  const speeds = Object.values(sp).map(x => ({ ...x, stint: med2(x.stint), hot: med2(x.hot), runs: x.runs.size, drivers: x.drivers.size }));
  for (const x of speeds) {
    const b = speeds.filter(y => y.w === x.w && y.c === base).sort((p, q) => q.runs - p.runs)[0];
    x.ref = !!b && b === x; x.refWing = b ? b.wing : null;
    for (const k of ['stint', 'hot']) { x[k].dv = b && b !== x && x[k].v != null && b[k].v != null ? x[k].v - b[k].v : null; x[k].dvs = b && b !== x && x[k].vs != null && b[k].vs != null ? x[k].vs - b[k].vs : null; }
  }
  const order = rows.map(r => r.car);
  speeds.sort((x, y) => (x.w === y.w ? 0 : x.w === 'ip' ? -1 : 1) || order.indexOf(x.c) - order.indexOf(y.c) || String(x.wing).localeCompare(String(y.wing), 'fi', { numeric: true }));
  const noSpeed = S.filter(s => s.laps.some(l => !l.pit) && !s.laps.some(l => l.v > 0)).length;
  return { ws, weather, speeds, noSpeed, base, cars, drivers, rows, matrix, curves, baseAdj, sigma, dof: F ? F.dof : null, nStint: ST.length, nHot: HT.length, lapsPer24h };
}
if (typeof module !== 'undefined') module.exports = { analyse, median, fit };
