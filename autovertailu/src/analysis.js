// Car comparison with driver adjustment and 95 % confidence intervals.
//
// Race pace: for every driver-car pair with at least MIN_LAPS clean stint laps we take the median lap.
// Model: median[d,c] = level[d] + effect[c], effect[baseline] = 0, fitted by weighted least squares.
// Weight of a pair = 1 / SE², SE = 1.2533 · σ / √n (standard error of a median), σ = pooled robust lap scatter.
// Pairs disagree more than lap scatter explains, because a car suits one driver better than another.
// That extra variance is estimated from the data (χ²) but blended with a prior: car-to-driver fit varies
// by about FIT_SD seconds, worth PRIOR_DOF observations. With little data the prior keeps the interval
// steady instead of letting it jump with chance; with more data the measured disagreement takes over.
// Hotlap: best lap per driver-car pair, unweighted least squares, interval from residual scatter only.
// No manual threshold: a car is faster or slower only when its whole 95 % interval is on one side of zero.
const MIN_LAPS = 3, FIT_SD = 0.5, PRIOR_DOF = 4;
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

// cells: [{d, c, y, w}]; returns levels, effects with SE and t, or null if the baseline has no data
function fit(cells, base, residualOnly) {
  const linked = new Set([base]), ld = new Set(); let grew = true;
  while (grew) { grew = false; for (const x of cells) { if (linked.has(x.c) && !ld.has(x.d)) { ld.add(x.d); grew = true; } if (ld.has(x.d) && !linked.has(x.c)) { linked.add(x.c); grew = true; } } }
  const cl = cells.filter(x => linked.has(x.c));
  if (!cl.some(x => x.c === base)) return null;
  const D = [...new Set(cl.map(x => x.d))], C = [...new Set(cl.map(x => x.c))].filter(c => c !== base);
  const p = D.length + C.length, M = Array.from({ length: p }, () => Array(p).fill(0)), v = Array(p).fill(0);
  const cols = x => [D.indexOf(x.d), x.c === base ? -1 : D.length + C.indexOf(x.c)].filter(i => i >= 0);
  for (const x of cl) { const k = cols(x); for (const i of k) { v[i] += x.w * x.y; for (const j of k) M[i][j] += x.w; } }
  const inv = invert(M); if (!inv) return null;
  const beta = inv.map(r => r.reduce((s, a, j) => s + a * v[j], 0));
  const a = {}, b = { [base]: 0 }; D.forEach((d, i) => a[d] = beta[i]); C.forEach((c, j) => b[c] = beta[D.length + j]);
  let chi2 = 0; for (const x of cl) chi2 += x.w * (x.y - a[x.d] - b[x.c]) ** 2;
  const dof = cl.length - p;
  let scale, t;
  if (residualOnly) { scale = dof > 0 ? chi2 / dof : null; t = tq(dof); }
  else {
    const prior = 1 + FIT_SD * FIT_SD * mean(cl.map(x => x.w));
    scale = (PRIOR_DOF * prior + chi2) / (PRIOR_DOF + dof); t = tq(PRIOR_DOF + dof);
  }
  const se = { [base]: 0 }; C.forEach((c, j) => se[c] = scale == null ? null : Math.sqrt(inv[D.length + j][D.length + j] * scale));
  const pairs = c => c === base ? [] : cl.filter(x => x.c === c).map(x => { const y = cl.find(y => y.d === x.d && y.c === base); return y ? { d: x.d, delta: x.y - y.y } : null; }).filter(Boolean);
  return { a, b, se, t, dof, pairs, linked };
}

function verdictOf(delta, ci, nPairs) {
  if (delta == null) return 'Ei vertailukelpoinen: kukaan ei ole ajanut sekä tätä että vertailuautoa';
  if (ci == null) return 'Liian vähän dataa luotettavuuden arvioon';
  if (nPairs < 2) return delta + ci < 0 ? 'Suuntaa antavasti nopeampi, tarvitaan toinen kuski' : delta - ci > 0 ? 'Suuntaa antavasti hitaampi, tarvitaan toinen kuski' : 'Ei mitattavaa eroa, tarvitaan toinen kuski';
  return delta + ci < 0 ? 'Nopeampi' : delta - ci > 0 ? 'Hitaampi' : 'Ei mitattavaa eroa';
}

function analyse(sessions, opt) {
  const S = sessions.filter(s => s.on !== false);
  const ST = S.filter(s => s.kind !== 'hot'), HT = S.filter(s => s.kind === 'hot');
  const cars = [...new Set(S.map(s => s.car))];
  const drivers = [...new Set(S.map(s => s.driver))];
  const base = cars.includes(opt.baseline) ? opt.baseline : (cars.find(c => /aston/i.test(c)) || cars[0]);

  // race pace cells
  const cell = {};
  for (const s of ST) for (const l of s.laps) if (!l.pit) {
    const k = s.driver + '\u0001' + s.car;
    (cell[k] = cell[k] || { d: s.driver, c: s.car, t: [] }).t.push(l.time);
  }
  const cells = Object.values(cell).filter(x => x.t.length >= MIN_LAPS);
  let num = 0, den = 0; for (const x of cells) { const s = rsd(x.t); num += (x.t.length - 1) * s * s; den += x.t.length - 1; }
  const sigma = den && num > 0 ? Math.sqrt(num / den) : 1;
  for (const x of cells) { x.y = median(x.t); x.n = x.t.length; x.se = 1.2533 * sigma / Math.sqrt(x.n); x.w = 1 / (x.se * x.se); }
  const F = fit(cells, base, false);
  const a = F ? F.a : {};

  // hotlap cells
  const hcell = {};
  for (const s of HT) for (const l of s.laps) if (!l.pit) {
    const k = s.driver + '\u0001' + s.car;
    const x = hcell[k] = hcell[k] || { d: s.driver, c: s.car, y: Infinity, w: 1 };
    x.y = Math.min(x.y, l.time);
  }
  const hcells = Object.values(hcell);
  const H = fit(hcells, base, true);

  const hasCell = (d, c) => a[d] != null && cells.some(x => x.d === d && x.c === c);
  const adjLaps = c => { const out = []; for (const s of ST) if (s.car === c && hasCell(s.driver, c)) for (const l of s.laps) if (!l.pit) out.push(l.time - a[s.driver]); return out; };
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
  const matrix = drivers.map(d => ({ d, cells: Object.fromEntries(cars.map(c => { const x = cell[d + '\u0001' + c], h = hcell[d + '\u0001' + c]; return [c, x || h ? { m: x ? median(x.t) : null, n: x ? x.t.length : 0, ok: !!x && x.t.length >= MIN_LAPS, hot: h ? h.y : null } : null]; })) }));
  const baseAdj = median(adjLaps(base)) || 0;
  const curves = cars.map(c => { const by = {}; for (const s of ST) if (s.car === c && hasCell(s.driver, c)) for (const l of s.laps) if (!l.pit && l.stintLap) (by[l.stintLap] = by[l.stintLap] || []).push(l.time - a[s.driver] - baseAdj); return { car: c, pts: Object.keys(by).map(Number).sort((x, y) => x - y).map(k => [k, median(by[k]), by[k].length]) }; });
  return { base, cars, drivers, rows, matrix, curves, baseAdj, sigma, dof: F ? F.dof : null, nStint: ST.length, nHot: HT.length, lapsPer24h };
}
if (typeof module !== 'undefined') module.exports = { analyse, median, fit };
