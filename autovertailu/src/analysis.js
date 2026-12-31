// Car comparison with driver adjustment and 95 % confidence intervals.
//
// Race pace: median clean stint lap for every driver, weather and car with at least MIN_LAPS laps.
// Model: median[d,w,c] = level[d,w] + effect[c], effect[baseline] = 0. The level is separate for each weather,
// so cars are only ever compared inside one weather and a fast weather never helps a car.
// Errors (generalized least squares): lap scatter SE² = (1.2533 · σ)² / n, plus how a car suits a driver.
// Suitability varies by about 0.5 s: FIT_CAR of it follows the driver and car, FIT_SETUP the driver and setup into
// every weather, FIT_WX is specific to one weather (root sum of squares). Two setups of one car share FIT_CAR. Therefore one driver in two weathers does not count as two drivers.
// The overall scale is estimated from the data (χ²) but blended with that prior, worth PRIOR_DOF observations:
// with little data the interval stays steady, with more data the measured disagreement takes over.
// Hotlap: best lap, same structure, but the interval comes from residual scatter only.
// No manual threshold: a car is faster or slower only when its whole 95 % interval is on one side of zero.
const MIN_LAPS = 3, FIT_CAR = 0.3, FIT_SETUP = 0.265, FIT_WX = 0.3, PRIOR_DOF = 4;
// a competitor is a car, or a car and a setup joined with SEP
const SEP = '¦', carOf = c => c.split(SEP)[0];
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
  // unscaled variance of the difference between two competitors
  const ix = c => C.indexOf(c), iv = (p1, q1) => p1 < 0 || q1 < 0 ? 0 : inv[G.length + p1][G.length + q1];
  const uv = (c1, c2) => iv(ix(c1), ix(c1)) + iv(ix(c2), ix(c2)) - 2 * iv(ix(c1), ix(c2));
  const weights = c => { const j = C.indexOf(c); return new Map(j < 0 ? [] : cl.map((x, q) => [x, L[G.length + j][q]])); };
  return { a, b, se, t, dof, pairs, linked, chi2, weights, uv, scale };
}
const same = (x, z, car, setup) => x.d !== z.d || carOf(x.c) !== carOf(z.c) ? 0 : car + (x.c === z.c ? setup : 0);
const paceV = (x, z) => (x === z ? x.se ** 2 + FIT_WX ** 2 : 0) + same(x, z, FIT_CAR ** 2, FIT_SETUP ** 2);
const hotV = (x, z) => (x === z ? 0.36 : 0) + same(x, z, 0.36, 0.28);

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
  if (delta == null) return 'Ei vertailukelpoinen: kukaan ei ole ajanut sekä tätä että vertailukohtaa';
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
      verdict: isBase ? 'Vertailukohta' : !has ? 'Ei stinttiä vielä' : verdictOf(delta, ci, pairs.length),
      adj: adjLaps(c),
      hot: hc.length ? Math.min(...hc.map(x => x.y)) : null, hotDelta, hotCi, hotPairs,
      hotVerdict: isBase || !hc.length ? null : hotDelta == null ? 'Ei vertailukelpoinen' : hotCi == null ? 'Liian vähän dataa luotettavuuden arvioon' : hotDelta + hotCi < 0 ? 'Nopeampi' : hotDelta - hotCi > 0 ? 'Hitaampi' : 'Ei mitattavaa eroa'
    };
  });
  const ord = r => r.isBase ? 0 : r.delta ?? r.hotDelta ?? 1e9;
  rows.sort((x, y) => ord(x) - ord(y));
  // interval of the difference between two competitors, for the ranking
  const gapCi = (c1, c2) => F && F.linked.has(c1) && F.linked.has(c2) ? F.t * Math.sqrt(F.scale * F.uv(c1, c2)) : null;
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
  return { gapCi, ws, weather, speeds, noSpeed, base, cars, drivers, rows, matrix, curves, baseAdj, sigma, dof: F ? F.dof : null, nStint: ST.length, nHot: HT.length, lapsPer24h };
}

// ---------- tyre wear, % of tread per lap. Descriptive only: median over runs, then over drivers.
// Zones run from the car's left to right, so the outer edge is L on the left tyres and R on the right ones.
const TYRE = ['LF', 'RF', 'LR', 'RR'], zoneName = i => TYRE[Math.floor(i / 3)] + ' ' + (i % 3 === 1 ? 'keskiosa' : (i % 3 === 0) === (Math.floor(i / 3) % 2 === 0) ? 'ulkoreuna' : 'sisäreuna');
function tyreWear(sessions, { baseline, view, rows }) {
  const by = {}, wx = s => s.w || 'ip', S = sessions.filter(s => s.on !== false && s.kind !== 'hot' && (!view || wx(s) === view));
  for (const s of S) for (const r of s.tw || []) if (r.d >= 3) { const k = wx(s) + '\u0001' + s.car, g = by[k] = by[k] || { w: wx(s), c: s.car, D: {}, n: 0 }; (g.D[s.driver] = g.D[s.driver] || []).push(r.u.map(u => u / r.d)); g.n++; }
  const G = Object.values(by), med = L => L[0].map((_, i) => median(L.map(x => x[i])));
  for (const g of G) { g.dr = Object.fromEntries(Object.entries(g.D).map(([d, L]) => [d, med(L)])); g.z = med(Object.values(g.dr)); g.corner = TYRE.map((_, i) => mean(g.z.slice(3 * i, 3 * i + 3))); g.worst = g.z.indexOf(Math.max(...g.z)); }
  for (const g of G) {
    const b = G.find(x => x.w === g.w && x.c === baseline), C = b && b !== g ? Object.keys(g.dr).filter(d => b.dr[d]) : [], r = rows.find(x => x.car === g.c);
    g.pairs = C.length; g.diff = C.length ? 100 * (mean(C.map(d => mean(g.dr[d]) / mean(b.dr[d]))) - 1) : null;
    g.tankLaps = r && r.tankLaps; g.left = g.tankLaps ? 100 - g.z[g.worst] * g.tankLaps : null;
  }
  const o = c => rows.findIndex(r => r.car === c);
  G.sort((x, y) => (x.w === y.w ? 0 : x.w === 'ip' ? -1 : 1) || o(x.c) - o(y.c));
  return { rows: G, noRead: S.filter(s => s.tw && !s.tw.some(r => r.d >= 3)).length, old: S.filter(s => !s.tw && !s.sample).length };
}

// ---------- setups: which runs were driven with the same one
// Same h = same adjustments. Ride heights move with the fuel load, so they are compared only between runs that
// started with the same garage fuel; otherwise the name decides. Returns Map(session -> { key, label, setup }).
function setupKeys(sessions) {
  const groups = [], out = new Map();
  for (const s of sessions) {
    const u = s.setup, G = groups.filter(g => g.car === s.car);
    let g = null;
    if (!u) g = G.find(g => !g.u);
    else {
      const C = G.filter(g => g.u && g.u.h === u.h), fuel = g => g.m.filter(x => x.fuel === u.fuel);
      g = C.find(g => fuel(g).some(x => x.hf === u.hf)) || C.find(g => !fuel(g).length && g.m.some(x => x.name === u.name)) || C.find(g => !fuel(g).length);
    }
    if (!g) groups.push(g = { car: s.car, u, m: [] });
    if (u) g.m.push(u);
    out.set(s, g);
  }
  for (const car of new Set(groups.map(g => g.car))) {
    const G = groups.filter(g => g.car === car), used = {};
    for (const g of G) {
      if (!g.u) { g.key = car + (G.length > 1 ? SEP + '?' : ''); g.label = G.length > 1 ? 'setup ei tiedossa' : ''; continue; }
      const clean = g.m.find(x => !x.mod), base = (clean || g.u).name || 'nimetön'; let l = base + (clean ? '' : ', muokattu');
      used[l] = (used[l] || 0) + 1; if (used[l] > 1) l += ' (' + used[l] + ')';
      g.label = l; g.key = car + SEP + g.u.h + G.filter(x => x.u && x.u.h === g.u.h).indexOf(g);
      // values from the run with most garage fuel, normally the stint
      const b = g.m.filter(x => x.v).sort((x, y) => parseFloat(y.fuel) - parseFloat(x.fuel))[0]; g.v = b ? { fuel: b.fuel, v: b.v } : null;
    }
  }
  return new Map([...out].map(([s, g]) => [s, { key: g.key, label: g.label, v: g.v }]));
}

// ---------- sectors
// Start of each section as a lap fraction, name by corner numbers, type by the slowest corner in it.
// Limits are at the end of a straight, just before the braking.
const SEG = [[.0212, 'T1', 'h'], [.0418, 'T2–T3', 'h'], [.0702, 'T4–T5', 'h'], [.1089, 'T6–T7', 'k'], [.1531, 'T8–T10', 'h'], [.2019, 'T11–T13', 'k'], [.2350, 'suora → T14', 's'], [.3143, 'T14', 'h'], [.36, 'T15–T16', 'h'], [.4013, 'T17', 'n'], [.4086, 'T18–T19', 'k'], [.4408, 'T20–T21', 'h'], [.4768, 'T22–T23', 'k'], [.5156, 'T24', 'k'], [.5350, 'T25', 'n'], [.6205, 'T26', 'h'], [.6397, 'T27', 'h'], [.67, 'T28–T29', 'k'], [.6971, 'T30–T33', 'n'], [.7352, 'T34–T35', 'k'], [.7696, 'T36', 'n'], [.79, 'suora → T37', 's'], [.8163, 'T37–T39', 'k'], [.86, 'suora → T40', 's'], [.9725, 'T40', 'h']];
const SEGTYPE = { h: ['Hitaat mutkat', 'hitaissa mutkissa'], k: ['Keskinopeat mutkat', 'keskinopeissa mutkissa'], n: ['Nopeat mutkat', 'nopeissa mutkissa'], s: ['Suorat', 'suorilla'] };
const MINISEG = Array.from({ length: 252 }, (_, m) => { const p = (m + .5) / 252; let i = SEG.length - 1; while (i >= 0 && p < SEG[i][0]) i--; return i < 0 ? SEG.length - 1 : i; });
const msCache = new WeakMap(), miniOf = l => { let a = msCache.get(l); if (!a) { a = Array.isArray(l.ms) ? l.ms : (l.ms.match(/.../g) || []).map(x => parseInt(x, 36) / 1000); msCache.set(l, a); } return a; };
// two-sided 0.05 / 25 quantile of t: a section counts as measured only if it holds for all 25 sections together
const T998 = [[4, 7.17], [5, 5.89], [6, 5.21], [7, 4.79], [8, 4.50], [10, 4.14], [12, 3.93], [15, 3.73], [20, 3.55], [30, 3.39], [60, 3.23], [1e9, 3.09]];
const tqAll = dof => T998.find(x => dof <= x[0])[1];

// Same driver-adjusted model as for the lap, one fit per section. Suitability variance is shared out by time,
// and the scale is pooled over the sections, so a single section does not get a lucky narrow interval.
function sectors(sessions, { baseline, view, kind }) {
  const wx = s => s.w || 'ip', S = sessions.filter(s => s.on !== false && (!view || wx(s) === view) && (s.kind === 'hot') === (kind === 'hot'));
  const cell = {};
  for (const s of S) for (const l of s.laps) if (!l.pit && l.ms) { const k = [s.driver, wx(s), s.car].join('\u0001'), x = cell[k] = cell[k] || { d: s.driver, w: wx(s), c: s.car, L: [], st: {} }; x.L.push(l); const q = s.id + '|' + l.stint; (x.st[q] = x.st[q] || []).push(l); }
  let cells = Object.values(cell);
  if (kind === 'hot') for (const x of cells) x.L = [x.L.reduce((a, l) => l.time < a.time ? l : a)];
  else cells = cells.filter(x => x.L.length >= MIN_LAPS);
  if (!cells.some(x => x.c === baseline)) return null;
  for (const x of cells) x.s = x.L.map(l => { const a = miniOf(l), o = SEG.map(() => 0); a.forEach((t, m) => o[MINISEG[m]] += t); return o; });
  const lap = median(cells.filter(x => x.c === baseline).flatMap(x => x.L.map(l => l.time)));
  const block = units => {
    const R = units.map(ix => {
      const val = x => x.s.map(o => ix.reduce((a, i) => a + o[i], 0)), V = cells.map(val), t = median(V.flat());
      let num = 0, den = 0; V.forEach(v => { if (v.length > 1) { const q = rsd(v); num += (v.length - 1) * q * q; den += v.length - 1; } });
      const sg = kind === 'hot' || !(num > 0) ? 0.003 * t : Math.sqrt(num / den), f = t / lap;
      const cl = cells.map((x, i) => ({ d: x.d, w: x.w, c: x.c, y: median(V[i]), se: (kind === 'hot' ? 1 : 1.2533 / Math.sqrt(V[i].length)) * sg, x }));
      const F = fit(cl, baseline, (x, z) => (x === z ? x.se ** 2 + f * FIT_WX ** 2 : 0) + f * same(x, z, FIT_CAR ** 2, FIT_SETUP ** 2));
      return { F, t: median(cl.filter(x => x.c === baseline).map(x => x.y)) };
    });
    if (R.some(r => !r.F)) return null;
    const dof = PRIOR_DOF + R.reduce((a, r) => a + r.F.dof, 0), scale = (PRIOR_DOF + R.reduce((a, r) => a + r.F.chi2, 0)) / dof;
    return { R, dof, scale };
  };
  const B = block(SEG.map((_, i) => [i])), TY = block(Object.keys(SEGTYPE).map(k => SEG.map((_, i) => i).filter(i => SEG[i][2] === k)));
  if (!B || !TY) return null;
  const cars = [...B.R[0].F.linked], out = {};
  for (const c of cars) {
    const se = (r, b) => Math.sqrt(b.scale * r.F.uv(c, baseline));
    const seg = B.R.map(r => ({ d: r.F.b[c], ci: tq(B.dof) * se(r, B), all: tqAll(B.dof) * se(r, B) }));
    const type = Object.fromEntries(Object.keys(SEGTYPE).map((k, i) => [k, { d: TY.R[i].F.b[c], ci: tq(TY.dof) * se(TY.R[i], TY) }]));
    // minisectors with the weights of their own section, moved to add up to the section
    const mini = Array(252).fill(0);
    if (c !== baseline) SEG.forEach((_, i) => {
      const W = [...B.R[i].F.weights(c)], M = MINISEG.map((q, m) => q === i ? m : -1).filter(m => m >= 0); let sum = 0;
      for (const m of M) { mini[m] = W.reduce((a, [x, w]) => a + w * median(x.x.L.map(l => miniOf(l)[m])), 0); sum += mini[m]; }
      for (const m of M) mini[m] += (seg[i].d - sum) / M.length;
    });
    // pace change over five laps of a stint, median of pairwise slopes
    const pre = new Map(), sum = l => { let o = pre.get(l); if (!o) { o = SEG.map(() => 0); miniOf(l).forEach((t, m) => o[MINISEG[m]] += t); pre.set(l, o); } return o; };
    const slope = kind === 'hot' ? null : SEG.map((_, i) => { const q = []; for (const x of cells) if (x.c === c) for (const L of Object.values(x.st)) if (L.length >= 4) for (let a = 0; a < L.length; a++) for (let b = a + 1; b < L.length; b++) q.push((sum(L[b])[i] - sum(L[a])[i]) / (L[b].stintLap - L[a].stintLap)); return q.length ? 5 * median(q) : null; });
    out[c] = { seg, type, mini, slope, drivers: new Set(cells.filter(x => x.c === c).map(x => x.d)).size, pairs: B.R[0].F.pairs(c).length };
  }
  return { cars, by: out, base: B.R.map(r => r.t), lap };
}
if (typeof module !== 'undefined') module.exports = { analyse, median, fit, sectors, setupKeys, tyreWear, SEG, SEGTYPE };
