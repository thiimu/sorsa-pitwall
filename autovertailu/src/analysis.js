// Car comparison with driver adjustment.
function median(a) { if (!a.length) return null; const s = [...a].sort((x, y) => x - y), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; }
function mean(a) { return a.length ? a.reduce((x, y) => x + y, 0) / a.length : null; }
function sd(a) { if (a.length < 2) return null; const m = mean(a); return Math.sqrt(a.reduce((s, x) => s + (x - m) ** 2, 0) / (a.length - 1)); }

function analyse(sessions, opt) {
  const minLaps = opt.minLaps || 3, thr = opt.threshold || 1.5;
  const S = sessions.filter(s => s.on !== false);
  const cars = [...new Set(S.map(s => s.car))];
  const drivers = [...new Set(S.map(s => s.driver))];
  const base = cars.includes(opt.baseline) ? opt.baseline : (cars.find(c => /aston/i.test(c)) || cars[0]);
  // clean laps per driver-car
  const cell = {};
  for (const s of S) for (const l of s.laps) if (!l.pit) {
    const k = s.driver + '\u0001' + s.car;
    (cell[k] = cell[k] || { d: s.driver, c: s.car, t: [], f: [] }).t.push(l.time);
    if (l.fuel > 0) cell[k].f.push(l.fuel);
  }
  const cells = Object.values(cell).filter(x => x.t.length >= minLaps);
  for (const x of cells) x.m = median(x.t);
  // fit m = a[d] + b[c], b[base] = 0
  const a = {}, b = {};
  for (const d of drivers) a[d] = 0; for (const c of cars) b[c] = 0;
  for (let it = 0; it < 300; it++) {
    for (const d of drivers) { const r = cells.filter(x => x.d === d); if (r.length) a[d] = mean(r.map(x => x.m - b[x.c])); }
    for (const c of cars) { const r = cells.filter(x => x.c === c); if (r.length) b[c] = mean(r.map(x => x.m - a[x.d])); }
    const sh = b[base] || 0; for (const c of cars) b[c] -= sh; for (const d of drivers) a[d] += sh;
  }
  // which cars are linked to the baseline through shared drivers
  const linked = new Set([base]); let grew = true;
  const linkedD = new Set();
  while (grew) {
    grew = false;
    for (const x of cells) {
      if (linked.has(x.c) && !linkedD.has(x.d)) { linkedD.add(x.d); grew = true; }
      if (linkedD.has(x.d) && !linked.has(x.c)) { linked.add(x.c); grew = true; }
    }
  }
  const baseSd = sd(adjLaps(base));
  function adjLaps(c) { const out = []; for (const s of S) if (s.car === c && a[s.driver] != null && cells.some(x => x.d === s.driver && x.c === c)) for (const l of s.laps) if (!l.pit) out.push(l.time - a[s.driver]); return out; }
  const rows = cars.map(c => {
    const raw = [], fuel = [], tank = [];
    for (const s of S) if (s.car === c) { if (s.tankL) tank.push(s.tankL); for (const l of s.laps) if (!l.pit) { raw.push(l.time); if (l.fuel > 0) fuel.push(l.fuel); } }
    const adj = adjLaps(c);
    // within-stint degradation slope, pooled
    let sxy = 0, sxx = 0;
    for (const s of S) if (s.car === c) {
      const by = {}; for (const l of s.laps) if (!l.pit) (by[l.stint] = by[l.stint] || []).push(l);
      for (const k in by) { const L = by[k]; if (L.length < 3) continue; const mx = mean(L.map(l => l.stintLap)), my = mean(L.map(l => l.time)); for (const l of L) { sxy += (l.stintLap - mx) * (l.time - my); sxx += (l.stintLap - mx) ** 2; } }
    }
    const shared = cells.filter(x => x.c === c).map(x => x.d).filter(d => c !== base && cells.some(y => y.d === d && y.c === base));
    const pairs = shared.map(d => ({ d, delta: cells.find(x => x.d === d && x.c === c).m - cells.find(x => x.d === d && x.c === base).m }));
    const fm = median(fuel), tk = median(tank);
    const delta = linked.has(c) && cells.some(x => x.c === c) ? b[c] : null;
    const s2 = sd(adj);
    let verdict;
    if (c === base) verdict = 'Vertailuauto';
    else if (delta == null) verdict = 'Ei vertailukelpoinen: kukaan ei ole ajanut sekä tätä että vertailuautoa';
    else if (delta <= -thr) verdict = shared.length >= 2 && (baseSd == null || s2 == null || s2 <= baseSd + 0.3) ? 'Selvästi nopeampi' : (shared.length < 2 ? 'Lupaava, tarvitaan toinen kuski' : 'Nopeampi, mutta epätasaisempi');
    else if (delta >= thr) verdict = 'Hitaampi';
    else verdict = 'Ei riittävää eroa';
    return {
      car: c, isBase: c === base, laps: raw.length, drivers: [...new Set(cells.filter(x => x.c === c).map(x => x.d))],
      rawMedian: median(raw), best: raw.length ? Math.min(...raw) : null, sd: s2,
      fuel: fm, tank: tk, tankLaps: fm && tk ? tk / fm : null, deg: sxx ? sxy / sxx : null,
      delta, pairs, verdict, adj
    };
  });
  rows.sort((x, y) => (x.isBase ? -1 : y.isBase ? 1 : (x.delta ?? 1e9) - (y.delta ?? 1e9)));
  const matrix = drivers.map(d => ({ d, effect: a[d], cells: Object.fromEntries(cars.map(c => { const x = cell[d + '\u0001' + c]; return [c, x ? { m: median(x.t), n: x.t.length, ok: x.t.length >= minLaps } : null]; })) }));
  // degradation curve: median driver-adjusted time per stint lap, relative to baseline median
  const baseAdj = median(adjLaps(base)) || 0;
  const curves = cars.map(c => { const by = {}; for (const s of S) if (s.car === c && cells.some(x => x.d === s.driver && x.c === c)) for (const l of s.laps) if (!l.pit && l.stintLap) (by[l.stintLap] = by[l.stintLap] || []).push(l.time - a[s.driver] - baseAdj); return { car: c, pts: Object.keys(by).map(Number).sort((x, y) => x - y).filter(k => by[k].length >= 1).map(k => [k, median(by[k]), by[k].length]) }; });
  return { base, cars, drivers, rows, matrix, curves, baseAdj, thr };
}
if (typeof module !== 'undefined') module.exports = { analyse, median };
