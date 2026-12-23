/* Sorsa: harjoitusajot (Bridge 3.23, runs/{kone-lähtöaika}) → automallin ja kuskien mitatut arvot.
   Yksi rivi = yksi ajo (lähtö varikolta → pitti tai ESC). laps = [aika s, kulutus l, tyyppi 0 = tavallinen | 1 = pitti | 2 = turva-auto, TrackWetness].
   Kaikki kierrokset mukana (myös offtrack); pois vain pitti- ja turva-autokierrokset ja yli 107 % kuskin mediaanista. Alle 3 kierroksen kuski ei vaikuta. */
(function () {
  'use strict';
  const C = ['LF', 'RF', 'LR', 'RR'], med = a => Sorsa.med(a), key = n => String(n || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60);
  const MIN = 3;
  const roster = S => [...new Set(Object.values(S.config?.cars || {}).flatMap(c => (c && c.drivers) || []).filter(Boolean))];

  /* Kuka ajoi: Driverissa annettu nimi > iRacingin nimi, jos se on kuskilistalla > saman koneen edellinen vastaus (3 h) > ei tiedossa */
  function drivers(S, L) {
    const W = S.runw || {}, R = roster(S), last = {};
    L.slice().sort((a, b) => a.ts - b.ts).forEach(r => { const w = W[r.id], prev = last[r.m + '|' + r.user]; let d = w && w.d != null ? w.d : null, how = 'annettu';
      if (d == null) { if (R.includes(r.user)) { d = r.user; how = 'iRacing' } else if (prev && r.ts - prev.ts < 10800) { d = prev.d; how = 'sama kuin edellinen' } else how = '' }
      r.d = d || null; r.how = d ? how : ''; if (w && w.d != null) last[r.m + '|' + r.user] = { d: w.d, ts: r.te || r.ts }; else if (prev && d === prev.d) prev.ts = r.te || r.ts });
    return L;
  }
  function list(S, o = {}) {
    const L = Object.entries(S.runs || {}).filter(([, r]) => r && r.ts).map(([id, r]) => ({ ...r, id, laps: (Array.isArray(r.laps) ? r.laps : Object.values(r.laps || {})).filter(Boolean), mk: key(r.car) }));
    drivers(S, L);
    L.forEach(r => { r.wet = r.laps.length ? r.laps.filter(l => l[3] >= 3).length > r.laps.length / 2 : false; const G = r.laps.filter(l => !l[2] && l[0] > 0), m = G.length ? med(G.map(l => l[0])) : null; r.good = G.filter(l => l[0] <= m * 1.07);
      /* tavalliset kierrokset: vähintään 7 % alle tavallisen kulutuksen ajetut säästökierrokset eivät kuulu kisavauhtiin */
      const FG = r.good.map(l => l[1]).filter(x => x > 0), fm = FG.length ? med(FG) : 0, fn = fm ? med(FG.filter(x => x >= fm * 0.98)) : 0; r.norm = r.good.filter(l => !(l[1] > 0 && l[1] < fn * 0.93));
      r.lap = r.norm.length ? med(r.norm.map(l => l[0])) : null; const F = r.norm.map(l => l[1]).filter(x => x > 0); r.fpl = F.length ? med(F) : null;
      const age = r.age0 ? C.map(c => r.age0[c]) : null; r.n = r.laps.length;
      /* kuluma %/kierros renkaittain: käytetty pinta / matka, jolta se kertyi (wd voi olla useamman ajon mitta, jos lukema ei päivittynyt välissä) */
      const wd = r.wd ? C.map(c => r.wd[c]) : null; r.wear = r.used && wd && wd.every(x => x >= 0.9) ? C.map((c, i) => r.used[c] / wd[i]) : null; if (r.wear && !(r.wear.reduce((a, b) => a + b, 0) > 0)) r.wear = null;
      r.wlaps = wd ? Math.min(...wd) : 0; r.short = r.wlaps < 4; r.newT = !!(age && age.every(a => a != null && a < 0.2)) });
    return L.filter(r => (!o.tid || !r.tid || r.tid === o.tid) && (!o.mk || r.mk === o.mk)).sort((a, b) => b.ts - a.ts);
  }
  /* Ajojen mitatut arvot. w = { kuski: suunnitellut kierrokset } painottaa kuskien keskiarvon; ilman painoja kaikki samanarvoisia. */
  function values(S, o = {}) {
    const all = list(S, o), L = all.filter(r => !r.wet && !(S.runw && S.runw[r.id] && S.runw[r.id].x)), by = {}, V = { runs: all.filter(r => r.laps.length).length, laps: 0, drivers: {}, wetRuns: all.length - L.length, old: all.filter(r => r.laps.length && Sorsa.vnum && Sorsa.vnum(r.v) < Sorsa.vnum('3.24')).length }, byId = Object.fromEntries(all.map(r => [r.id, r]));
    L.forEach(r => { const k = r.d || ''; (by[k] = by[k] || []).push(...r.norm) });
    Object.entries(by).forEach(([d, G]) => { const m = med(G.map(l => l[0])), A = G.filter(l => l[0] <= m * 1.07); V.laps += A.length; if (A.length < MIN) return; const F = A.map(l => l[1]).filter(x => x > 0); V.drivers[d] = { n: A.length, lap: med(A.map(l => l[0])), fpl: F.length >= MIN ? med(F) : null } });
    const D = Object.entries(V.drivers), W = o.w || {}, any = D.some(([d]) => W[d] > 0), wt = d => any ? (W[d] || 0) : 1;
    const avg = f => { let a = 0, b = 0; D.forEach(([d, x]) => { const q = wt(d); if (x[f] > 0 && q > 0) { a += q * x[f]; b += q } }); return b ? a / b : null };
    V.lap = avg('lap'); V.fpl = avg('fpl');
    /* varikkokäynnit: ajo → pitti → seuraava ajo samalla koneella */
    const loss = [], rate = [], tt = [], full = [];
    L.forEach(n => { const r = n.prev && byId[n.prev]; if (!r || !r.pit || r.pit.rep) return; /* vertailukierros: pitin molemmin puolin ajetut, muuten saman kuskin (tai kaikkien) tavalliset kierrokset */
      let G = [...r.norm, ...n.norm]; if (!G.length) G = by[n.d || ''] || []; if (!G.length) G = by[r.d || ''] || []; if (!G.length) G = Object.values(by).flat(); const m = G.length ? med(G.map(l => l[0])) : 0; let s = 0, k = 0, sc = false;
      for (let i = r.laps.length - 1; i >= (r.prev ? 1 : 0) && r.laps[i][2] & 1; i--) { s += r.laps[i][0]; k++; sc = sc || r.laps[i][2] === 3 } const ki = k; for (let i = 0; i < n.laps.length && n.laps[i][2] & 1; i++) { s += n.laps[i][0]; k++; sc = sc || n.laps[i][2] === 3 }
      /* sisääntulokierros on joko edellisen ajon lopussa (ruutu maaliviivan jälkeen) tai tämän ajon ensimmäisessä kierroksessa (ruutu ennen viivaa).
         Jos edellisen ajon ainoa kierros oli sekä ulos- että sisäänajo, häviötä ei voi erottaa. */
      const sure = ki || r.laps.length && !(r.laps.length === 1 && r.laps[0][2] & 1);
      if (m && k > ki && sure && !sc) { const x = s - k * m - r.pit.stall; if (x > 5 && x < 200) loss.push(x) }
      /* tankkausnopeus vain ajalta, jolloin bensa nousi (ft); renkaiden aika = muu palveluaika. Korjauspitti ei kelpaa. */
      const q = r.pit, ch = (q.ch || []).length; if (q.add > 5 && q.ft > 2) rate.push(q.add / q.ft);
      if (ch && q.act > 2) { const x = (q.act - (q.ft || 0)) / ch; if (x > 0.5 && x < 30) tt.push(x); if (q.add > 5) full.push({ a: q.add, s: q.stall, ch }) } });
    if (loss.length) V.loss = med(loss); if (rate.length) V.rate = med(rate); if (tt.length) V.tt = med(tt);
    if (full.length) V.full = { s: med(full.map(b => b.s)), add: med(full.map(b => b.a)), ch: full[0].ch };
    /* kuluma: mediaani pitkistä ajoista (vähintään puolet pisimmästä); pelkän lyhyen ajon lukema on arvio */
    const wa = L.filter(r => r.wear).sort((a, b) => b.wlaps - a.wlaps), wr = wa[0], wl = wr ? wa.filter(r => r === wr || r.wlaps >= 4 && r.wlaps >= wr.wlaps / 2) : []; if (wr) V.wear = { rate: C.map((_, i) => med(wl.map(r => r.wear[i]))), runs: wl.length, laps: Math.round(wr.wlaps), short: wr.short, src: wr.wsrc };
    /* renkaan hidastus: saman kuskin peräkkäiset ajot samoilla renkailla, verrataan kierroksia samalla bensamäärällä */
    const sl = []; L.forEach(n => { const r = n.prev && byId[n.prev]; if (!r || r.wet || (n.chg || []).length || !r.d || r.d !== n.d || !(r.f0 > 0) || !(n.f0 > 0)) return;
      const lv = x => { let f = x.f0; return x.laps.map((l, i) => { const q = { t: l[0], f, i, ok: !l[2] && x.good.includes(l) && !(l[1] > 0 && x.fpl && l[1] < x.fpl * 0.95) }; f -= l[1] || x.fpl || 0; return q }).filter(q => q.ok) }, a = lv(r), b = lv(n), fp = r.fpl || n.fpl || 1, ds = [];
      b.forEach(q => { const z = a.slice().sort((x, y) => Math.abs(x.f - q.f) - Math.abs(y.f - q.f))[0]; if (z && Math.abs(z.f - q.f) <= fp * 0.6) ds.push((q.t - z.t) / (r.laps.length + q.i - z.i)) }); if (ds.length >= 2) sl.push({ v: med(ds), n: ds.length }) });
    if (sl.length) V.slow = { perLap: Math.max(0, med(sl.map(x => x.v))), n: sl.reduce((a, x) => a + x.n, 0) };
    /* säästön hinta: saman ajon vähintään 2 säästökierrosta (vähintään 7 % alle tavallisen) vs. tavalliset, % aikaa / % bensaa */
    const sv = []; L.forEach(r => { const F = r.good.filter(l => l[1] > 0); if (F.length < 3 || !r.d) return; const f = med(F.map(l => l[1])), hi = F.filter(l => l[1] >= f * 0.98), fn = med(hi.map(l => l[1])), tn = med(hi.map(l => l[0])), lo = F.filter(l => l[1] < fn * 0.93); if (lo.length < 2 || hi.length < 2) return;
      sv.push({ p: Math.max(0, (Sorsa.mean(lo.map(l => l[0])) / tn - 1) / (1 - Sorsa.mean(lo.map(l => l[1])) / fn)), s: 1 - Sorsa.mean(lo.map(l => l[1])) / fn, n: lo.length }) });
    const pr = sv.length ? med(sv.map(x => x.p)) : 0; if (pr > 0.005) V.save = { price: med(sv.map(x => x.p)), s: med(sv.map(x => x.s)), n: sv.reduce((a, x) => a + x.n, 0) };
    return V;
  }
  window.SorsaRuns = { list, values, key, roster, MIN };
})();
