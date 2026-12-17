// Car comparison with driver adjustment.
// Race pace: median of clean laps from stint runs. Hotlap: best lap from hotlap runs.
function median(a) { if (!a.length) return null; const s = [...a].sort((x, y) => x - y), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; }
function mean(a) { return a.length ? a.reduce((x, y) => x + y, 0) / a.length : null; }
function sd(a) { if (a.length < 2) return null; const m = mean(a); return Math.sqrt(a.reduce((s, x) => s + (x - m) ** 2, 0) / (a.length - 1)); }

// cells: [{d, c, m}] -> m ≈ a[d] + b[c], b[base] = 0
function fitCells(cells, cars, drivers, base) {
  const a = {}, b = {};
  for (const d of drivers) a[d] = 0; for (const c of cars) b[c] = 0;
  for (let it = 0; it < 300; it++) {
    for (const d of drivers) { const r = cells.filter(x => x.d === d); if (r.length) a[d] = mean(r.map(x => x.m - b[x.c])); }
    for (const c of cars) { const r = cells.filter(x => x.c === c); if (r.length) b[c] = mean(r.map(x => x.m - a[x.d])); }
    const sh = b[base] || 0; for (const c of cars) b[c] -= sh; for (const d of drivers) a[d] += sh;
  }
  const linked = new Set([base]), linkedD = new Set(); let grew = true;
  while (grew) {
    grew = false;
    for (const x of cells) {
      if (linked.has(x.c) && !linkedD.has(x.d)) { linkedD.add(x.d); grew = true; }
      if (linkedD.has(x.d) && !linked.has(x.c)) { linked.add(x.c); grew = true; }
    }
  }
  const delta = c => linked.has(c) && cells.some(x => x.c === c) && cells.some(x => x.c === base) ? b[c] : null;
  const pairs = c => c === base ? [] : cells.filter(x => x.c === c).map(x => { const y = cells.find(y => y.d === x.d && y.c === base); return y ? { d: x.d, delta: x.m - y.m } : null; }).filter(Boolean);
  return { a, b, delta, pairs };
}

function analyse(sessions, opt) {
  const minLaps = opt.minLaps || 3, thr = opt.threshold || 1.5;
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
  const cells = Object.values(cell).filter(x => x.t.length >= minLaps);
  for (const x of cells) x.m = median(x.t);
  const F = fitCells(cells, cars, drivers, base), a = F.a;

  // hotlap cells: best lap per driver and car
  const hcell = {};
  for (const s of HT) for (const l of s.laps) if (!l.pit) {
    const k = s.driver + '\u0001' + s.car;
    const x = hcell[k] = hcell[k] || { d: s.driver, c: s.car, m: Infinity, n: 0 };
    x.m = Math.min(x.m, l.time); x.n++;
  }
  const hcells = Object.values(hcell);
  const H = fitCells(hcells, cars, drivers, base);

  const hasCell = (d, c) => cells.some(x => x.d === d && x.c === c);
  const adjLaps = c => { const out = []; for (const s of ST) if (s.car === c && hasCell(s.driver, c)) for (const l of s.laps) if (!l.pit) out.push(l.time - a[s.driver]); return out; };
  const baseSd = sd(adjLaps(base));
  const rows = cars.map(c => {
    const raw = [], fuel = [], tank = [];
    for (const s of ST) if (s.car === c) { const tk = s.tankEff ?? s.tankL; if (tk) tank.push(tk); for (const l of s.laps) if (!l.pit) { raw.push(l.time); if (l.fuel > 0) fuel.push(l.fuel); } }
    const adj = adjLaps(c);
    let sxy = 0, sxx = 0;
    for (const s of ST) if (s.car === c) {
      const by = {}; for (const l of s.laps) if (!l.pit) (by[l.stint] = by[l.stint] || []).push(l);
      for (const k in by) { const L = by[k]; if (L.length < 3) continue; const mx = mean(L.map(l => l.stintLap)), my = mean(L.map(l => l.time)); for (const l of L) { sxy += (l.stintLap - mx) * (l.time - my); sxx += (l.stintLap - mx) ** 2; } }
    }
    const pairs = F.pairs(c), delta = F.delta(c), s2 = sd(adj);
    const hc = hcells.filter(x => x.c === c);
    const fm = median(fuel), tk = median(tank);
    let verdict;
    if (c === base) verdict = 'Vertailuauto';
    else if (!cells.some(x => x.c === c)) verdict = 'Ei stinttiä vielä';
    else if (delta == null) verdict = 'Ei vertailukelpoinen: kukaan ei ole ajanut sekä tätä että vertailuautoa';
    else if (delta <= -thr) verdict = pairs.length >= 2 && (baseSd == null || s2 == null || s2 <= baseSd + 0.3) ? 'Selvästi nopeampi' : (pairs.length < 2 ? 'Lupaava, tarvitaan toinen kuski' : 'Nopeampi, mutta epätasaisempi');
    else if (delta >= thr) verdict = 'Hitaampi';
    else verdict = 'Ei riittävää eroa';
    return {
      car: c, isBase: c === base, laps: raw.length, drivers: [...new Set(cells.filter(x => x.c === c).map(x => x.d))],
      rawMedian: median(raw), best: raw.length ? Math.min(...raw) : null, sd: s2,
      fuel: fm, tank: tk, tankLaps: fm && tk ? tk / fm : null, deg: sxx ? sxy / sxx : null,
      delta, pairs, verdict, adj,
      hot: hc.length ? Math.min(...hc.map(x => x.m)) : null, hotDelta: H.delta(c), hotPairs: H.pairs(c), hotDrivers: hc.map(x => x.d)
    };
  });
  rows.sort((x, y) => (x.isBase ? -1 : y.isBase ? 1 : (x.delta ?? x.hotDelta ?? 1e9) - (y.delta ?? y.hotDelta ?? 1e9)));
  const matrix = drivers.map(d => ({ d, effect: a[d], cells: Object.fromEntries(cars.map(c => { const x = cell[d + '\u0001' + c], h = hcell[d + '\u0001' + c]; return [c, x || h ? { m: x ? median(x.t) : null, n: x ? x.t.length : 0, ok: !!x && x.t.length >= minLaps, hot: h ? h.m : null } : null]; })) }));
  const baseAdj = median(adjLaps(base)) || 0;
  const curves = cars.map(c => { const by = {}; for (const s of ST) if (s.car === c && hasCell(s.driver, c)) for (const l of s.laps) if (!l.pit && l.stintLap) (by[l.stintLap] = by[l.stintLap] || []).push(l.time - a[s.driver] - baseAdj); return { car: c, pts: Object.keys(by).map(Number).sort((x, y) => x - y).map(k => [k, median(by[k]), by[k].length]) }; });
  return { base, cars, drivers, rows, matrix, curves, baseAdj, thr, nStint: ST.length, nHot: HT.length };
}
if (typeof module !== 'undefined') module.exports = { analyse, median };
