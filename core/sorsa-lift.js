/* Sorsa Lift (3.37): missä jarrutuksissa kaasu kannattaa nostaa aiemmin, montako metriä, paljonko bensaa säästyy ja paljonko aikaa menee.
   Lähtötieto on yksi kierros 10 m välein: {dm, t [s], v [km/h], th [%], br [%]} (Coachin telemetria tai .ibt) ja kierroksen kulutus.
   Auto rullaa nostokohdasta, kunnes sen nopeus kohtaa kuskin oman jarrutuskäyrän: jarrutus alkaa siis samalla tavalla mutta myöhemmin.
   Radan kaltevuus päätellään täyskaasun kiihtyvyydestä ennen nostoa: rullatessa auto hidastuu ilmanvastuksen, moottorijarrutuksen ja mäen mukaan. */
(function (root) {
  'use strict';
  /* Moottorijarrutus vaihde päällä: teho lähes vakio (45 W/kg), joten hidastuvuus on suurempi hitaassa vauhdissa (mitattu GT3-telemetriasta: noin 1,5 m/s² 108 km/h, 0,8 m/s² 216 km/h) */
  const EB = v => 45 / v, RR = 0.2, VMIN = 25;   // RR = vierintävastus (m/s²), VMIN = hitain nopeus (m/s), jolta nostoa ehdotetaan

  /* Moottorin teho/massa (P) ja ilmanvastus (d) täyskaasun kiihtyvyyksistä: a = P/v − RR − d·v² */
  function carFit(v, a, th) {
    let s11 = 0, s12 = 0, s22 = 0, y1 = 0, y2 = 0, n = 0;
    for (let i = 3; i < v.length - 3; i++) { if (v[i] < 40 || th[i - 3] < 0.95 || th[i] < 0.95 || th[i + 3] < 0.95 || Math.abs(a[i]) > 6) continue; const p = 1 / v[i], q = -v[i] * v[i], y = a[i] + RR; s11 += p * p; s12 += p * q; s22 += q * q; y1 += p * y; y2 += q * y; n++ }
    const D = s11 * s22 - s12 * s12; let P = n > 80 && Math.abs(D) > 1e-9 ? (y1 * s22 - y2 * s12) / D : 0, d = P ? (y2 * s11 - y1 * s12) / D : 0;
    const ok = P > 80 && P < 450 && d > 1e-4 && d < 2e-3; return ok ? { P, d, n, ok } : { P: 220, d: 6e-4, n, ok: false };   // liian vähän suoria: tavallinen GT-auto
  }

  /* o: {fpl = kierroksen kulutus l} → {zones, fit, k} */
  function analyze(tr, o = {}) {
    const n = Math.min(tr.v.length, tr.t.length, tr.th.length, tr.br.length), h = tr.dm || 10; if (n < 60) return null;
    const v = [], th = [], br = []; for (let i = 0; i < n; i++) { v.push(Math.max(3, tr.v[i] / 3.6)); th.push(Math.min(1, Math.max(0, tr.th[i] / 100))); br.push(tr.br[i] / 100) }
    const a = v.map((x, i) => { const p = Math.max(0, i - 1), q = Math.min(n - 1, i + 1); return (v[q] * v[q] - v[p] * v[p]) / (2 * h * (q - p)) });
    const fit = carFit(v, a, th), raw = v.map((x, i) => Math.max(-1.5, Math.min(1.5, a[i] - fit.P / x + RR + fit.d * x * x)));
    fit.g = raw.map((_, i) => { let t = 0, m = 0; for (let q = Math.max(0, i - 8); q <= i + 2 && q < n; q++) if (th[q] >= 0.95) { t += raw[q]; m++ } return m ? t / m : 0 });
    const dt = v.map(x => h / x); let sum = 0; th.forEach((x, i) => sum += x * dt[i]);
    const k = o.fpl > 0 && sum > 0 ? o.fpl / sum : 0, zones = [];   // l/s täydellä kaasulla
    for (let i = 1; i < n;) {
      if (th[i] < 0.95) { i++; continue }
      let j = i; while (j < n && th[j] >= 0.95) j++;            // j = kohta, jossa kuski nostaa nyt
      let b = j; while (b < n && b - j <= Math.ceil(v[Math.min(j, n - 1)] / h) && br[b] < 0.1) b++;
      const len = j - i; let dur = 0; for (let q = i; q < j; q++) dur += dt[q];
      if (j < n - 3 && dur > 2 && b < n && br[b] >= 0.1 && v[j - 1] > VMIN) {
        let e = b; while (e < n - 1 && (v[e + 1] <= v[e] + 0.05 || br[e + 1] > 0.1)) e++;   // jarrutuksen loppu
        /* mäen vaikutus (m/s²): täyskaasulla mitattu kiihtyvyys − laskettu; noston jälkeen sama kuin juuri ennen sitä */
        const g = q => fit.g[Math.min(q, j - 3)] ?? 0, c = [{ m: 0, l: 0, s: 0 }];
        for (let x = 1; x <= Math.min(len - 1, 40); x++) {
          let vc = v[j - x], s = 0, l = 0, q = j - x, hit = false;
          for (; q < e; q++) {
            const ac = g(q) - RR - EB(vc) - fit.d * vc * vc, v2 = vc * vc + 2 * ac * h, nx = Math.sqrt(Math.max(9, v2));
            if (q >= j - 1 && nx >= v[q + 1]) { const g0 = v[q] - vc, g1 = nx - v[q + 1], w = g0 + g1 > 1e-6 ? Math.min(1, Math.max(0, g0 / (g0 + g1))) : 0; s += w * h * (2 / (vc + v[q] * (1 - w) + v[q + 1] * w) - 1 / (v[q] * (1 - w / 2) + v[q + 1] * w / 2)); hit = true; break }
            if (nx < 8) break;
            s += h * (2 / (vc + nx) - 2 / (v[q] + v[q + 1])); l += th[q] * k * 2 * h / (v[q] + v[q + 1]); vc = nx;
          }
          if (!hit) break; c.push({ m: x * h, l, s: Math.max(0, s) });
        }
        if (c.length > 1) zones.push({ i: j, b, p: b / (n - 1), pe: e / (n - 1), v: v[j - 1] * 3.6, c });
      }
      i = Math.max(j, i + 1);
    }
    return { zones, fit, k, n, h, fpl: o.fpl || null };
  }

  /* Halvin tapa säästää target litraa: joka jarrutuksen käyrän kupera verho, askeleet halvimmasta alkaen. only = joukko sallittuja vyöhykkeitä */
  function steps(z, zi) {
    const S = [], c = z.c; let i = 0;
    for (;;) { let b = -1, bp = Infinity; for (let j = i + 1; j < c.length; j++) { const dl = c[j].l - c[i].l; if (dl <= 1e-6) continue; const p = (c[j].s - c[i].s) / dl; if (p < bp - 1e-9) { bp = p; b = j } } if (b < 0) return S; S.push({ zi, p: bp, a: c[i], b: c[b] }); i = b }
  }
  function plan(A, target, only) {
    const S = A.zones.flatMap((z, i) => only && !only.has(i) ? [] : steps(z, i)).sort((x, y) => x.p - y.p || x.b.m - y.b.m), at = {}; let l = 0, s = 0, rate = 0;
    for (const x of S) { if (l >= target - 1e-6) break; const dl = x.b.l - x.a.l, w = Math.min(1, (target - l) / dl); at[x.zi] = { m: x.a.m + w * (x.b.m - x.a.m), l: x.a.l + w * dl, s: x.a.s + w * (x.b.s - x.a.s) }; l += w * dl; s += w * (x.b.s - x.a.s); rate = x.p }
    return { l, s, rate, reach: l >= target - 1e-3, list: Object.entries(at).map(([i, x]) => ({ ...x, z: A.zones[i], zi: +i })).sort((x, y) => x.z.i - y.z.i) };
  }
  /* Enintään max jarrutusta (muistettava lista): valitaan eniten säästävät ja jaetaan säästö niiden kesken */
  function pick(A, target, max) {
    const all = plan(A, target); if (!max || all.list.length <= max) return all;
    let best = null; for (const t of [target, target * 2, target * 3]) { const top = plan(A, t).list.sort((x, y) => y.l - x.l).slice(0, max).map(x => x.zi), q = plan(A, target, new Set(top)); if (!best || q.reach && !best.reach || q.reach === best.reach && (q.reach ? q.s < best.s : q.l > best.l)) best = q }
    return best;
  }
  root.SorsaLift = { analyze, plan, pick, carFit };
  if (typeof module !== 'undefined') module.exports = root.SorsaLift;
})(typeof window !== 'undefined' ? window : globalThis);
