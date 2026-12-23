/* Sorsa: stint planin laskenta ja taulukko. Pitwall, Planner ja Sorsa Driver käyttävät samaa, joten suunnitelma on kaikissa sama.
   SorsaPlan.make(getS) palauttaa funktiot, jotka lukevat kisan tilaa getS():stä (sama rakenne kuin tietokannan d-osa).
   Planner antaa muokatun tilan (valitun taktiikan ja auton arvot) esikatseluun ennen käyttöönottoa.
   Ladataan sorsa-core.js:n ja sorsa-models.js:n jälkeen. */
(function () {
  const CORN = ['LF', 'RF', 'LR', 'RR'];
  const TYRE_LIMIT = 20;   // pienin sallittu rengasta jäljellä (%), kun auton arvoa ei ole asetettu
  const esc = s => Sorsa.esc(s);
  const klo = t => t == null ? '–' : 'klo ' + Sorsa.hms(((Math.round(t / 60) * 60 % 86400) + 86400) % 86400).slice(0, -3).replace(':', '.');

  function make(getS) {
    const St = () => { const s = getS() || {}; for (const k of ['cars', 'drivers', 'pits', 'laps', 'stops', 'temps']) if (!s[k] || typeof s[k] !== 'object') s[k] = {}; return s };
    const R = () => Sorsa.rulesOf(St().config);
    const isRace = () => { const t = St().session?.type; return !t || /race/i.test(t) };
    const effCls = num => { const S = St(); return S.config?.cars?.[num]?.cls || (S.field?.rows || []).find(r => String(r.num) === String(num))?.cls || '' };
    const ruleCls = num => St().config?.cars?.[num]?.cls || Sorsa.classOf(R(), num, effCls(num)) || effCls(num);   // luokka sääntöjen nimellä (numeroalueet)
    const roster = num => (St().config?.cars?.[num]?.drivers || []).filter(Boolean);   // kiertojärjestys = Asetusten kuskilista

    /* ---------- kuskit ---------- */
    function swapsOf(num) {
      const S = St(), sw = (S.drivers?.[num]?.swaps || []).filter(Boolean).slice().sort((a, b) => a.lap - b.lap);
      if (!sw.length || sw[0].lap > 0) { const first = roster(num)[0]; if (first) sw.unshift({ lap: 0, name: first, auto: true }) }
      return sw;
    }
    function lapsByDriver(num, a, b) { const sw = swapsOf(num), out = {}; sw.forEach((s, i) => { const e = i + 1 < sw.length ? sw[i + 1].lap : Infinity, lo = Math.max(a, s.lap), hi = Math.min(b, e); if (hi > lo) out[s.name] = (out[s.name] || 0) + hi - lo }); return out }
    function rotation(num) {
      const S = St(), pre = preRace(), car = pre ? {} : carNowOf(num), sw = pre ? [] : swapsOf(num), ros = roster(num);
      const laps = car.laps || 0, tot = {}; ros.forEach(d => tot[d] = 0);
      sw.forEach((s, i) => { const end = i + 1 < sw.length ? sw[i + 1].lap : laps; tot[s.name] = (tot[s.name] || 0) + Math.max(0, end - s.lap) });
      const cur = sw.length ? sw[sw.length - 1] : null, n = ros.length || Object.keys(tot).length;
      const lim = Sorsa.driverLimits(R(), n, carP(num).lt, raceLen(), raceLapsEst(num));
      return { cur: cur?.name || '–', cons: cur ? Math.max(0, laps - cur.lap) : 0, tot, lc: lim.lc, lt: lim.lt, n };
    }
    /* Kuskit, jotka eivät ole Asetusten kuskilistassa (esim. iRacing-nimi eri kuin asetettu nimi): rajat ja kierto menisivät väärin. */
    const dist = (a, b) => { a = a.toLowerCase(); b = b.toLowerCase(); const d = Array.from({ length: b.length + 1 }, (_, i) => i); for (let i = 1; i <= a.length; i++) { let p = d[0]; d[0] = i; for (let j = 1; j <= b.length; j++) { const t = d[j]; d[j] = Math.min(d[j] + 1, d[j - 1] + 1, p + (a[i - 1] === b[j - 1] ? 0 : 1)); p = t } } return d[b.length] };
    function similarNames(num) { const L = roster(num), out = []; for (let i = 0; i < L.length; i++) for (let j = i + 1; j < L.length; j++) if (dist(L[i], L[j]) <= 2) out.push([L[i], L[j]]); return out }
    function unknownDrivers(num) { const ros = new Set(roster(num)); return [...new Set((St().drivers?.[num]?.swaps || []).filter(s => s && !s.auto).map(s => s.name))].filter(n => n && !ros.has(n)) }

    /* ---------- renkaat ---------- */
    /* Pitissä vaihdetut renkaat: Bridgen kirjaus + päätelmä seuraavasta pitistä (kuluma parani = vaihdettiin, vaikka vaihtoa ei kirjattu). */
    function changedAt(num, e) {
      const S = St(), ch = new Set(e?.changed || []), L = Object.values(S.pits?.[num] || {}).filter(x => x && x.lap > e.lap && x.wear).sort((a, b) => a.lap - b.lap)[0];
      /* päätelmä vain, jos se on mahdollinen: renkaan ikä seuraavassa pitissä sopii vaihtoon tässä pitissä, ja ruutuaika riittää
         renkaanvaihtoon (splash 5 s ei ole renkaanvaihto; kuskinvaihdon jälkeen tulevan koneen Bridge ei tiedä renkaiden ikää) */
      const sp = Sorsa.stopOf ? Sorsa.stopOf(S, num, e.lap) : null, quick = sp && sp.stall != null && sp.stall < 8;
      if (L && e.wear && !quick) CORN.forEach(c => { const a = L.age && L.age[c]; if (a != null && a > L.lap - e.lap + 1) return; if (L.wear[c] != null && e.wear[c] != null && L.wear[c] > e.wear[c] + 1) ch.add(c) }); return [...ch];
    }
    function stintWear(num) {
      const S = St(), E = Object.values(S.pits?.[num] || {}).filter(e => e && e.stintLaps > 0).sort((a, b) => a.lap - b.lap), out = [];
      let prev = { LF: 100, RF: 100, LR: 100, RR: 100 };
      for (const e of E) {
        if (!e.wear) { prev = { LF: 100, RF: 100, LR: 100, RR: 100 }; continue }
        const rate = {};
        for (const c of CORN) {
          const w = e.wear[c]; if (w == null) continue;
          /* kuluma parani, mutta renkaan ikä ei sovi vaihtoon: lukema toisen koneen Bridgestä, ei kuluma tälle stintille */
          if (w > prev[c] + 1 && e.age?.[c] != null && e.age[c] > e.stintLaps + 1) continue;
          if (w > prev[c] + 1) prev[c] = 100;   // kuluma parani: rengas vaihdettiin edellisessä pitissä
          let r = (prev[c] - w) / e.stintLaps; if (r < 0 && e.age?.[c]) r = (100 - w) / e.age[c]; rate[c] = Math.max(0, r);
        }
        const by = lapsByDriver(num, e.stintStart, e.lap), drv = Object.entries(by).sort((a, b) => b[1] - a[1])[0]?.[0] || '–';
        out.push({ ...e, rate, by, drv });
        prev = { ...e.wear }; (e.changed || []).forEach(c => prev[c] = 100);
      }
      return out;
    }
    function fitWear(num) {
      const all = stintWear(num), long = all.filter(s => s.stintLaps >= 3), st = long.length ? long : all, model = {};   // 1–2 kierroksen stintti (splash) ei kerro kulumaa: lukeman tarkkuus ja mittaava kone vaihtelevat
      for (const c of CORN) {
        const pts = []; st.forEach(s => Object.entries(s.by).forEach(([d, l]) => { if (s.rate[c] != null) pts.push({ d, l, T: s.track ?? 25, r: s.rate[c] }) }));
        if (!pts.length) { model[c] = null; continue }
        const W = pts.reduce((a, p) => a + p.l, 0), mean = pts.reduce((a, p) => a + p.l * p.r, 0) / W, Tm = pts.reduce((a, p) => a + p.l * p.T, 0) / W;
        const drv = {}; pts.forEach(p => { const o = drv[p.d] || (drv[p.d] = { W: 0, r: 0, T: 0 }); o.W += p.l; o.r += p.l * p.r; o.T += p.l * p.T });
        Object.values(drv).forEach(o => { o.r /= o.W; o.T /= o.W });
        let num_ = 0, den = 0; pts.forEach(p => { const o = drv[p.d]; num_ += p.l * (p.T - o.T) * (p.r - o.r); den += p.l * (p.T - o.T) ** 2 });
        const Ts = pts.map(p => p.T), spread = Math.max(...Ts) - Math.min(...Ts);
        const b = (pts.length >= 4 && spread >= 3 && den > 0) ? num_ / den : null;
        // kuskikohtainen kuluma kutistetaan yhteisen keskiarvon suuntaan, kun kuskilla on vähän kierroksia (20 krs paino)
        const a = {}; Object.entries(drv).forEach(([d, o]) => { const own = o.r - (b || 0) * (o.T - Tm); a[d] = window.SorsaModels ? SorsaModels.shrink(own, o.W, mean, 20) : own });
        model[c] = { mean, Tm, b, a, a0: mean, n: pts.length };
      }
      return { model, st };
    }
    /* Renkaita jäljellä nyt (%): viimeisin mittaus pitistä ja kuluma sen jälkeen */
    function remNowOf(num, model) { const last = stintWear(num).slice(-1)[0], c = carNowOf(num), rem = {}; CORN.forEach(k => { const b = last && !(last.changed || []).includes(k) ? last.wear?.[k] ?? 100 : 100; rem[k] = b - ((model[k]?.a0) || 0) * Math.max(0, (c.laps || 0) - (last?.lap || 0)) }); return rem }
    /* maski (1=LF 2=RF 4=LR 8=RR) → teksti */
    const tyName = m => ({ 0: 'ei renkaita', 15: 'kaikki', 5: 'vasemmat', 10: 'oikeat', 3: 'etu', 12: 'taka' })[m] || CORN.filter((k, i) => m & (1 << i)).join(' ');
    /* Kuluneen renkaan hidastus (s/krs yhtä keskimääräistä kulumaprosenttia kohden) auton Planner-profiilista; 0, jos profiilia ei ole */
    const wearK = num => { const v = SorsaModels.slowPct(St().config?.planner?.[num]?.v, carCfg(num).lap), n = x => +String(x ?? '').replace(',', '.'), L = SorsaModels.lapSec(v.lap) || +carCfg(num).lap || 0, s = L > 0 && v.tslp != null ? n(v.tslp) * L / 100 : n(v.tsl), w = n(v.tw); return s > 0 && w >= 0 && w < 100 && v.tw !== '' ? s / (100 - w) : 0 };
    /* 3.23: rengasennuste renkaittain stint planin stinteille, jos mitään ei vaihdeta. need = viimeistään missä pitissä rengas on vaihdettava (null = kestää maaliin). */
    function tyreFc(num) {
      const { model, st } = fitWear(num); if (!st.length || !CORN.every(k => model[k])) return null;
      const now = remNowOf(num, model), R0 = { ...now }, tl = tyreLimit(num), rows = [], need = {};
      buildPlan(num).rows.filter(x => !x.past).forEach((x, i) => { const T = fcTemp(((x.cur ? T0(num) : x.tod) + x.end) / 2) ?? null; CORN.forEach(k => { R0[k] -= (rateAt(model[k], x.d, T ?? model[k].Tm) || 0) * x.laps; if (need[k] == null && R0[k] < tl) need[k] = Math.max(1, i) });
        rows.push({ n: i + 1, tod: x.end, laps: x.laps, rem: { ...R0 }, last: x.isLast, mask: x.tmask || 0, T }) });
      const must = CORN.reduce((m, k, i) => m | (need[k] === 1 ? 1 << i : 0), 0), pm = rows.length && !rows[0].last ? rows[0].mask : 0;
      return { now, rows, need, tl, must: rows.length > 1 ? must : 0, planMask: pm, miss: rows.length > 1 ? must & ~pm : 0, temp: CORN.some(k => model[k].b != null), n: st.length };
    }
    const T0 = num => timing(num).tod0;
    const rateAt = (m, d, T) => m ? ((m.a[d] ?? m.a0) + (m.b || 0) * (T - m.Tm)) : null;
    /* Rengasraja (% jäljellä): auton Planner-profiilin raja, jotta Pitwallin ja Plannerin optimit laskevat samalla rajalla; oletus TYRE_LIMIT (sama kuin Plannerin kentässä). */
    const tyreLimit = num => { const v = +String(St().config?.planner?.[num]?.v?.wl ?? '').replace(',', '.'); return v > 0 && v < 90 ? v : TYRE_LIMIT };
    function fcTemp(tod) {
      const S = St(), F = (S.config?.forecast || []).map(([t, v]) => { const [h, m] = String(t).split(':').map(Number); return [(h * 3600 + (m || 0) * 60), +v] }).filter(x => !isNaN(x[1]));
      if (!F.length) return S.session?.track ?? null;
      if (F.length === 1) return F[0][1];
      for (let i = 1; i < F.length; i++) while (F[i][0] < F[i - 1][0]) F[i][0] += 86400;   // ennuste yli keskiyön
      let x = tod % 86400; if (x < F[0][0]) x += 86400;
      for (let i = 0; i < F.length - 1; i++) { if (x >= F[i][0] && x <= F[i + 1][0]) { const t = (x - F[i][0]) / (F[i + 1][0] - F[i][0]); return F[i][1] + (F[i + 1][1] - F[i][1]) * t } }
      return x < F[0][0] ? F[0][1] : F[F.length - 1][1];
    }

    /* ---------- auto, pitit ja aika ---------- */
    const colorMap = () => Sorsa.driverColors(St());   // samat värit joka näkymässä
    /* Automallin profiili (config/models/{avain}): RT24h:ssa noin 10 mallia, joilla oma tankki, kulutus ja tankkausnopeus.
       Malli tulee Asetuksista tai iRacingista (kentän auto). Auton omat arvot voittavat mallin arvot. */
    const modelKey = name => String(name || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60);
    const modelOf = num => { const S = St(); return S.config?.cars?.[num]?.model || (S.field?.rows || []).find(r => String(r.num) === String(num))?.car || '' };
    const modelProf = num => { const k = modelKey(modelOf(num)); return (k && St().config?.models?.[k]) || {} };
    const carCfg = num => { const m = modelProf(num), c = St().config?.cars?.[num] || {}, o = {}; for (const k of ['lap', 'fpl', 'tank', 'rate', 'tt', 'loss', 'to', 'sim', 'res']) { const v = c[k] ?? m[k]; if (v != null) o[k] = v } return { ...c, ...o } };
    /* Kisan muiden autojen asetettujen arvojen mediaani: väliaikainen arvio autolle, jonka arvot puuttuvat */
    function otherCars(num) { const L = Object.entries(St().config?.cars || {}).filter(([n]) => n !== String(num)).map(([, c]) => c || {}), m = k => { const v = L.map(c => +c[k]).filter(x => x > 0); return v.length ? Sorsa.med(v) : null }; return { tank: m('tank'), fpl: m('fpl'), lap: m('lap') } }
    /* Auton arvot. Ennen kisaa: käsin tai käyttöön otettu arvo > automallin ehdotus > harjoituksessa mitattu > arvio.
       Kisassa: oma arvo (käsin kisan aikana) > mitattu, kun kierroksia on tarpeeksi > käyttöön otettu > automalli > arvio. */
    /* 3.38: tavallinen kulutus (norm). Mitattu kulutus on liian pieni, kun kierrokset on ajettu säästäen (nostelutavoite tai stintti, johon tankki ei muuten riitä):
       siitä laskettu tankkaus jäisi vajaaksi ja pakottaisi säästämään joka stintissä. Silloin käytetään suunnitelman kulutusta. Oma arvo ja märkä rata: sellaisenaan. */
    function normFpl(num, now, m, cfg, tank, res) {
      const S = St(), base = +cfg.fpl || 0; if (!(base > 0) || !(now < base * 0.995)) return now;
      const L = S.laps?.[num] || {}, lk = Object.keys(L).reduce((a, k) => Math.max(a, +k.slice(1) || 0), 0); if (L['l' + lk]?.wet) return now;
      if (m.lt > 0 && cfg.lap > 0 && m.lt > cfg.lap * 1.07) return base;   // turva-auton vauhti: tankataan tavallisen kulutuksen mukaan
      const E = Object.values(S.pits?.[num] || {}).filter(e => e && e.stintLaps > 0).sort((a, b) => a.lap - b.lap), q = S.config?.plan?.cars?.[num] || {}, need = [], sw = swapsOf(num), who = n => sw.filter(s => s.lap < n).pop()?.name, me = sw[sw.length - 1]?.name;   // kuskin oma arvo voi olla hänen aiemmasta säästöstintistään
      if (+q.sf > 0) need.push(+q.sf); for (const n of [...E.filter((e, i) => i === E.length - 1 || me && who(e.lap) === me).map(e => e.stintLaps), +q.stints?.[E.length], S.cars?.[num]?.stint]) if (n > 0 && n * base + res > tank + 1e-6) need.push((tank - res) / n);
      return need.length && now >= Math.min(...need) * 0.975 ? base : now;   // selvästi rajaa pienempi kulutus on auton oma, ei säästöä
    }
    function carP(num) {
      const S = St(), c = S.cars[num] || {}, cfg = carCfg(num), o = otherCars(num), pre = preRace(), m = Sorsa.measured(S, num) || {}, ow = k => Sorsa.ownVal(S, num, k);
      const tank = pre ? cfg.tank || c.tank || o.tank || 100 : ow('tank') || c.tank || cfg.tank || o.tank || 100;
      const own = !pre && ow('fpl'), use = pre ? cfg.fpl || m.fpl || c.fpl || c.fplEst || o.fpl || 3 : Sorsa.fuelPerLap(S, num, cfg.fpl || o.fpl || 3), now = own ? m.fpl || c.fpl || own : use;   // now = kulutus, jolla juuri nyt ajetaan (mitattu); fpl = kulutus, jolla suunnitellaan (oma arvo tai tavallinen)
      const live = c.avg5 || c.avg3 || c.estLap || (c.best ? c.best * 1.02 : null), lt = pre ? cfg.lap || m.lt || live || o.lap || 120 : ow('lap') || m.lt || cfg.lap || live || o.lap || 120;
      const miss = [!(cfg.lap || c.avg3 || c.avg5 || c.estLap || c.best) && 'kierrosaika', !(cfg.fpl || c.fpl || c.fplEst) && 'kulutus', !(cfg.tank || c.tank) && 'tankki'].filter(Boolean);
      const pv = parseFloat(S.config?.planner?.[num]?.v?.res), res = Math.max(0, +(cfg.res ?? (isFinite(pv) ? pv : 0.3)) || 0);   // varabensa: auton arvo (Taktiikka-paneeli) tai oletus 0,3 l
      const fpl = pre || own ? use : normFpl(num, now, m, cfg, tank, res);
      return { tank, fpl, now, lt, res, sl: Math.max(1, Math.floor((tank - res) / fpl + 1e-9)), est: !(m.fpl && m.lt), miss };
    }
    /* Pitti-ikkuna: sama laskenta Pitwallissa ja Driverissa (kierrosaika, tankki ja ajorajat samasta paikasta) */
    const pitWin = num => { const r = rotation(num), cp = carP(num), n = fuelCall(num), up = w => { if (w && !w.finish && w.by === 'bensa' && n != null) w.latest = Math.max(w.latest, (St().cars?.[num]?.laps || 0) + n); return w }; return up(Sorsa.pitWindow(St(), num, { fpl: cp.fpl, lt: cp.lt, remain: timing(num).remain, tank: cp.tank, consLeft: r.lc - r.cons, totLeft: r.lt - (r.tot[r.cur] || 0) })) };
    /* Kisassa mitatut pit lane loss ja tankkausnopeus */
    const measLoss = num => { const v = Object.values(St().stops?.[num] || {}).map(s => s && s.loss).filter(x => x > 0); return v.length ? Sorsa.med(v) : null };
    const measRate = num => { const S = St(), v = Object.values(S.pits?.[num] || {}).map(p => [p, p && Sorsa.stopOf(S, num, p.lap)]).filter(([p, sp]) => p && sp && !changedAt(num, p).length && p.fuelAdded > 2 && sp.stall > 3).map(([p, sp]) => p.fuelAdded / Math.max(1, sp.stall - (+S.config?.pitcal?.c || 2))); return v.length ? Sorsa.med(v) : null };
    /* Mistä suunnitelman luvut tulevat: [{ k, t, plan, meas, own, use }] */
    function values(num) {
      const S = St(), cfg = carCfg(num), m = Sorsa.measured(S, num) || {}, pre = preRace(), cp = carP(num), F = { lap: ['kierros', v => Sorsa.lap(v)], fpl: ['kulutus', v => Sorsa.dec(v, 2) + ' l/krs'], loss: ['pit lane loss', v => Sorsa.dec(v, 1) + ' s'], rate: ['tankkaus', v => Sorsa.dec(v, 2) + ' l/s'] };
      const M = { lap: m.lt, fpl: m.fpl, loss: measLoss(num), rate: measRate(num) };
      return Object.entries(F).map(([k, [t, f]]) => { const plan = +cfg[k] || null, meas = M[k] || null, own = !pre && !!Sorsa.ownVal(S, num, k); return { k, t, f, plan, meas, own, use: own || pre && plan ? 'plan' : meas ? 'meas' : plan ? 'plan' : 'est' } }).filter(x => x.plan || x.meas);
    }
    /* Kulutus vaihtui mitattuun niin, että tankillinen riittää eri kierrosmäärän: viesti pysyy, kunnes joku vastaa (config/ack/{auto}).
       Uusi viesti vasta, kun vaikutus stintin pituuteen muuttuu (0,15 kierroksen vara, ettei viesti vilku rajalla). */
    function valueMsgs() {
      const S = St(); if (preRace() || !isRace() || S.session?.state >= 5) return [];
      return Object.keys(S.config?.cars || {}).map(num => { const cfg = carCfg(num), m = Sorsa.measured(S, num), cp = carP(num); if (!m || !m.fpl || !(cfg.fpl > 0) || Sorsa.ownVal(S, num, 'fpl')) return null;
        const L = f => (cp.tank - cp.res) / f, x = L(cp.fpl), was = Math.floor(L(+cfg.fpl) + 1e-9), a = S.config?.ack?.[num], ack = a && a.sl > 0, ref = ack ? a.sl : was; if (ack ? !(x < ref - 0.15 || x > ref + 1.15) : Math.floor(x + 1e-9) === was) return null;
        return { num, sl: Math.max(1, Math.floor(x + 1e-9)), ref, plan: +cfg.fpl, meas: m.fpl, t: `#${num}: kulutus vaihtui mitattuun, ${Sorsa.dec(+cfg.fpl, 2)} → ${Sorsa.dec(m.fpl, 2)} l/krs. Tankillinen riittää nyt ${Math.max(1, Math.floor(x + 1e-9))} krs, oli ${ref}.` } }).filter(Boolean);
    }
    const valueMsgHTML = () => valueMsgs().map(x => `<span class="warn vmsg">${esc(x.t)} <button type="button" class="ghost" data-val="ok" data-num="${esc(x.num)}" data-sl="${x.sl}">OK</button> <button type="button" class="ghost" data-val="own" data-num="${esc(x.num)}" data-k="fpl">Pidä oma arvo ${Sorsa.dec(x.plan, 2)}</button></span>`).join('');
    /* Vastaus viestiin tai oman arvon vapautus: kirjoitettavat polut (config) */
    function valuePaths(d) { const cfg = carCfg(d.num), c = `cars/${d.num}`, ts = Math.round(Sorsa.now()); return d.val === 'ok' ? { [`ack/${d.num}`]: { sl: +d.sl, ts } } : d.val === 'own' ? { [`${c}/${d.k}`]: cfg[d.k], [`${c}/own/${d.k}`]: ts } : { [`${c}/own/${d.k}`]: null } }
    /* Rivi stint planiin: käytössä oleva arvo ja sen vieressä toinen */
    function valueLine(num, ed) {
      if (preRace()) return '';
      const V = values(num).map(x => { const u = x.use === 'meas' ? x.meas : x.plan, both = x.plan && x.meas && x.f(x.plan) !== x.f(x.meas);
        return `<span style="white-space:${x.own ? 'normal' : 'nowrap'}">${x.t} <b>${x.f(u)}</b> ${x.own ? `<b class="warn">oma arvo</b>${x.meas ? ` · mitattu ${x.f(x.meas)}` : ''}${ed ? ` <button type="button" class="ghost" data-val="free" data-num="${esc(num)}" data-k="${x.k}" style="min-height:26px;padding:1px 8px;font-size:12px">Käytä mitattua</button>` : ''}` : x.use === 'meas' ? `mitattu${both ? ` (suunnitelma ${x.f(x.plan)})` : ''}` : 'suunnitelmasta'}</span>` });
      return V.length ? `<div class="mute" style="font-size:13px;margin-top:2px;display:flex;flex-wrap:wrap;gap:2px 14px">${V.join('')}</div>` : '';
    }
    /* Turva-autopitti: montako pittiä maaliin, jos pitataan nyt (täysi tankki) tai jatketaan nykyisellä bensalla. */
    function scStops(num) { const c = St().cars[num] || {}, cp = carP(num), T = timing(num), L = Math.max(0, (T.remain || 0) / cp.lt), sl = Math.max(1, cp.sl), fl = c.fuel != null ? c.fuel / cp.fpl : sl;
      return { now: 1 + Math.ceil(Math.max(0, L - sl) / sl - 1e-9), later: Math.ceil(Math.max(0, L - fl) / sl - 1e-9) } }
    /* Kisan pituus: iRacingin session pituus kisan aikana, muuten Asetusten arvo, muuten 24 h. */
    function raceLen() { const S = St(), ss = S.session || {}; if (isRace() && ss.len > 0 && ss.len < 7 * 86400) return ss.len; return S.config?.raceLen > 0 ? S.config.raceLen : 24 * 3600 }
    /* Tankkausnopeus autokohtaisesti: mitattu omista piteistä ilman renkaanvaihtoa > auton arvo > yleinen asetus. */
    function carRate(num) { const S = St(), cfg = +carCfg(num).rate || 0, m = measRate(num); return Sorsa.ownVal(S, num, 'rate') || (preRace() ? cfg || m : m || cfg) || +S.config?.pitcal?.rate || 2 }
    /* Pitin kesto: pit lane loss (mitattu omista piteistä, auton arvo tai yleinen) + tankkaus + renkaat. */
    const nTyres = t => t === true ? 4 : typeof t === 'number' && t > 0 ? [1, 2, 4, 8].filter(b => t & b).length : 0;   // true = kaikki, luku = rengasmaski (1=LF 2=RF 4=LR 8=RR)
    function pitTime(num, litres, tyres) { const S = St(), pc = S.config?.pitcal || {}, cc = carCfg(num), ml = measLoss(num), nt = nTyres(tyres);
      const loss = Sorsa.ownVal(S, num, 'loss') || (preRace() ? +cc.loss || ml : ml || +cc.loss) || +pc.loss || 40, ft = Math.max(0, litres || 0) / carRate(num);
      if (cc.loss != null || cc.to != null) {   // auton arvot Plannerista: sama pittimalli kuin Plannerissa (lane loss + palvelu, vähintään 2 s)
        const tt = nt ? (+cc.to || 0) + nt * (+cc.tt || +pc.tt || 5.5) : 0, sim = cc.sim != null ? !!cc.sim : !!pc.sim;
        return loss + Math.max(2, sim ? Math.max(ft, tt) : ft + tt) }
      const tt = nt * (+cc.tt || +pc.tt || 5.5);
      return loss + (+pc.c || 2) + (pc.sim ? Math.max(ft, tt) : ft + tt) }
    /* Ennen kisaa (harjoitus, aika-ajo, gridi tai ei vielä sessiota) suunnitelma alkaa kisan alusta asetusten mukaan. */
    function preRace() { const S = St(), ss = S.session || {}; if (!ss.type || !isRace()) return true;
      const laps = Math.max(0, ...Object.keys(S.config?.cars || {}).map(n => S.cars?.[n]?.laps || 0));
      if (laps > 0) return false;   // oma auto ajanut kisassa: kisa on käynnissä
      if (ss.state != null) return ss.state < 4;   // Bridge 3.10: iRacingin SessionState (4 = kisa käynnissä)
      return laps === 0 && ss.len > 0 && ss.remain != null && ss.remain < 1200 && ss.remain < ss.len - 600 }   // vanhempi Bridge: gridin lähtölaskenta
    /* Oikea kellonaika (irl): erotus simun kellosta selaimen paikalliseen kelloon. Kisan aikana Bridgen datasta (sama hetki molemmilla kelloilla),
       ennen kisaa Asetusten "Kisan alku (oikea aika)" -kentästä, tai jos kisan alkua ei ole asetettu, harjoituksen kellosta (suunnitelma alkaa nyt). */
    function realOff() { const S = St(), ss = S.session || {}, now = Sorsa.now(), d = new Date(now * 1000), loc = d.getHours() * 3600 + d.getMinutes() * 60 + d.getSeconds(), st = startTod();
      const nowTod = ss.tod != null && ss.ts ? ss.tod + (now - ss.ts) : null, pre = preRace();
      if (!pre && nowTod != null) return loc - nowTod;
      const m = String(S.config?.startReal || '').match(/^(\d{1,2})[:.](\d{2})$/); if (m && pre) return (+m[1]) * 3600 + (+m[2]) * 60 - (st ?? nowTod ?? 14 * 3600);   // sama alku kuin timing()
      if (pre && st == null && nowTod != null) return loc - nowTod;
      return null }
    const irl = t => { const o = t == null ? null : realOff(); return o == null ? '' : klo(t + o).replace('klo ', '') };
    const tm = t => { const r = irl(t); return klo(t) + (r ? `<small class="irl" style="display:block;font-size:11px;color:var(--mute);font-weight:400">irl ${r}</small>` : '') };
    function startTod() { const m = String(St().config?.start || '').match(/^(\d{1,2})[:.](\d{2})$/); return m ? (+m[1]) * 3600 + (+m[2]) * 60 : null }
    function timing(num) { const ss = St().session || {}, now = Sorsa.now(), total = raceLen(), cp = carP(num), nowTod = ss.tod != null ? ss.tod + (now - (ss.ts || now)) : null;
      if (preRace()) { const st = startTod() ?? nowTod ?? 14 * 3600; return { remain: total, elapsed0: 0, tod0: st, start: st, lt: cp.lt, sl: cp.sl, pre: true } }
      const remain = ss.remain != null ? ss.remain - (now - (ss.ts || now)) : total, elapsed0 = Math.max(0, total - remain), tod0 = nowTod ?? (startTod() ?? 14 * 3600) + elapsed0;
      return { remain, elapsed0, tod0, start: tod0 - elapsed0, lt: cp.lt, sl: cp.sl, pre: false } }
    /* Kuskirajan %-yksikkö: luokan voittajan kierrokset. Kisan aikana luokan kärjen ennuste, ennen kisaa kisan pituus miinus pitit. */
    function raceLapsEst(num) { const cp = carP(num), T = timing(num);
      if (!T.pre) { const L = Sorsa.leaderLaps(St(), num, Math.max(0, T.remain)); if (L) return L }
      const L = raceLen() / cp.lt, stops = Math.max(0, Math.ceil(L / cp.sl) - 1); return Math.max(1, (raceLen() - stops * pitTime(num, cp.tank * 0.9, false)) / cp.lt) }
    const pitsDone = num => Object.values(St().pits?.[num] || {}).filter(e => e && e.stintLaps > 0).length;
    const mandPits = num => +(Sorsa.classInfo(R(), ruleCls(num)).mp) || 0;   // luokan pakolliset pitit (Asetukset)
    /* Käsin tehdyt muutokset, jotka uusi taktiikka tai Laske loppu uudelleen poistaa (tulevien stinttien pituudet ja renkaat).
       kept = käsin valitut kuskit ja spotterit: ne on sidottu kellonaikaan ja säilyvät. */
    function handEdits(num, q0) {
      const q = q0 || St().config?.plan?.cars?.[num] || {}, past = preRace() ? 0 : planMap(num).next - 1, lost = [], row = preRace() ? 0 : pastStints(num).length - past;   // row: taulukon rivinumero = suunnitelman numero + ylimääräiset pitit
      Object.keys(q.man || {}).filter(n => q.man[n] && +n > past && q.stints?.[n - 1] != null).sort((a, b) => a - b).forEach(n => lost.push(`stintti ${+n + row}: ${q.stints[n - 1]} krs`));
      Object.entries(q.over || {}).filter(([n, o]) => o && o.t != null && /^\d+$/.test(n) && +n > past).sort((a, b) => a[0] - b[0]).forEach(([n, o]) => lost.push(`pitti ${+n + row}: ${o.t === true || o.t === 15 ? 'kaikki renkaat' : !o.t ? 'ei renkaita' : tyShort(o.t) + ' renkaat'}`));
      return { lost, kept: Object.values(q.over || {}).filter(o => o && (o.d || o.s)).length };
    }
    /* Kuskin oma kulutus harjoitusajoista (vähintään 3 krs): riittääkö bensa juuri hänen stinttiinsä. RUNV: välimuisti ajojen määrällä. */
    let RUNV = null;
    function runVals(num) { const S = St(); if (!window.SorsaRuns || !S.runs) return null; const mk = modelKey(modelOf(num)), tid = S.config?.track?.tid || S.session?.tid || null, ks = Object.keys(S.runs), key = [num, mk, tid, ks.length, ks.reduce((a, k) => a + (S.runs[k]?.te || 0), 0), JSON.stringify(S.runw || 0)].join('|');
      RUNV = RUNV || {}; if (RUNV[num]?.key !== key) RUNV[num] = { key, v: mk ? SorsaRuns.values(S, { mk, tid }) : null }; return RUNV[num].v }
    function drvFuel(num, rows) { const V = runVals(num), cp = carP(num); if (!V) return []; const seen = {};
      (rows || buildPlan(num).rows).filter(x => !x.past && !x.cur).forEach(x => { const f = V.drivers[x.d]?.fpl; if (!(f > cp.fpl * 1.005)) return; const save = (1 - (cp.tank - cp.res) / x.laps / f) * 100; if (save > 0.5 && !(seen[x.d] && seen[x.d].save >= save)) seen[x.d] = { d: x.d, n: x.n, laps: x.laps, fpl: f, save } });
      return Object.values(seen).filter(x => x.save > (1 - (cp.tank - cp.res) / x.laps / cp.fpl) * 100 + 0.5) }
    /* Stintit, joihin bensa ei riitä edes 15 % säästäen (kulutus on noussut suunnitelman teon jälkeen) */
    const shortStints = (num, rows) => (rows || buildPlan(num).rows).filter(x => x.short && !x.past).map(x => ({ n: x.n, cur: !!x.cur, plan: x.short, can: Math.round((x.done || 0) + x.laps) }));
    /* Rikkooko taktiikka luokan sääntöjä: täysi pitti (tankki täyteen ja 4 rengasta joka pitissä) ja pakolliset pitit. q = plan.cars[num] tai ehdotus. */
    function ruleIssues(num, q0) {
      const q = q0 || St().config?.plan?.cars?.[num] || {}, W = [], n = (q.stints || []).length, mp = mandPits(num); if (!n) return W;
      if (Sorsa.mandatoryStop(R(), ruleCls(num))) { const bad = []; for (let i = 0; i < n; i++) { const o = q.over?.[i + 1]?.t, on = o != null ? o === true || o === 15 : q.tyres?.[i] == null ? true : !!q.tyres[i] && (q.tmask?.[i] == null || q.tmask[i] === 0 || q.tmask[i] === 15); if (!on) bad.push(i + 1) }
        if (bad.length) W.push(`luokan sääntö on täysi pitti joka kerta, mutta ${bad.length === 1 ? 'pitissä ' + bad[0] : bad.length + ' pitissä'} ei vaihdeta kaikkia renkaita`) }
      if (mp && n < mp) W.push(`${n} pittiä, sääntöjen mukaan vähintään ${mp}`);
      return W;
    }
    function spotAuto(num, todStart) { const q = St().config?.plan?.cars?.[num] || {}, sp = q.spotters || [], T = timing(num); return sp.length ? sp[Math.floor(Math.max(0, todStart - T.start) / ((q.shift || 3) * 3600)) % sp.length] : '' }

    /* Käsin valitut kuskit ja spotterit on sidottu suunniteltuun alkuaikaan (el = sekuntia kisan alusta), ei stintin numeroon:
       ylimääräinen pysähdys ei siirrä valintoja väärille stinteille. Vanhat numeroon sidotut valinnat (ilman el) toimivat numerolla. */
    function anchorer(ov) {
      const A = Object.entries(ov || {}).filter(([, o]) => o && o.el != null && (o.d || o.s)).map(([k, o]) => ({ k, ...o })), used = new Set();
      const fn = (el, dur, f) => { let best = null; for (const a of A) { if (!a[f] || used.has(a.k + f)) continue; const dd = Math.abs(a.el - el); if (dd <= Math.max(900, dur / 2) && (!best || dd < best.dd)) best = { a, dd } } if (best) { used.add(best.a.k + f); return best.a } return null };
      fn.left = f => A.filter(a => a[f] && !used.has(a.k + f));   // valinnat, jotka eivät osuneet mihinkään stinttiin
      return fn;
    }
    /* Pitit kentän pysähdyksistä autolle, jolla ei ole omaa Bridgeä (esim. tiimin toinen auto): kierros ja kellonaika, ei renkaita eikä bensaa. */
    function fieldStints(num) { const st = Object.values(St().stops?.[num] || {}).filter(x => x && x.lap > 0).sort((a, b) => a.lap - b.lap), out = []; let prev = 0;
      for (const x of st) { if (x.lap - prev < 2) continue; out.push({ lap: x.lap, stintStart: prev, stintLaps: x.lap - prev, tod: x.tod ?? null, field: true }); prev = x.lap }
      return out }
    /* Auton tila: oman Bridgen data, tai kenttädatasta (kierrokset, nykyisen stintin pituus), jos autolla ei ole omaa Bridgeä. */
    function carNowOf(num) { const S = St(); if (S.cars?.[num]) return S.cars[num]; const r = (S.field?.rows || []).find(x => String(x.num) === String(num)); return r ? { laps: r.laps, stint: r.stint, onPit: r.onPit, pct: r.prog != null && r.laps != null ? Math.min(0.999, Math.max(0, r.prog - r.laps)) : null, field: true } : {} }
    /* Suunnitelman stintit kiinni ajetuissa piteissä: jokainen ajettu stintti kuluttaa lähimmän määrän suunniteltuja stinttejä (0 = ylimääräinen pitti,
       2 = yksi pitti jäi väliin). Käsin valitut renkaat ja pituudet pysyvät siis omassa pitissään, vaikka väliin tulee ylimääräinen pysähdys.
       pi = ajetun stintin suunnitelmanumero (null = ylimääräinen), next = seuraava suunnitelman stintti (1…), shift = montako kierrosta tulevat pitit siirtyivät. */
    function planMap(num, P) {
      const q = St().config?.plan?.cars?.[num] || {}, L = (q.stints || []).map(Number); P = P || pastStints(num);
      if (!L.length) return { pi: P.map((_, i) => i + 1), next: P.length + 1, shift: 0 };
      let k = 0, at = 0, ex = null; const pi = P.map(x => { const s = x.laps; let best = 0, sum = 0, d = s; for (let j = 0; k + j < L.length; j++) { sum += L[k + j] || 0; const e = Math.abs(s - sum); if (e < d || e === d && !best) { d = e; best = j + 1 } if (sum > s) break }
        if (!best && k >= L.length) best = 1; at += s; if (best) { k += best; return k } ex = { lap: x.to ?? at }; return null });
      const planAt = L.slice(0, k).reduce((a, b) => a + (b || 0), 0); return { pi, next: k + 1, shift: P.length && k <= L.length ? at - planAt : 0, extra: ex };
    }
    /* Viimeisin ajettu stintti, joka poikkesi taktiikasta yli 2 kierrosta (esim. turva-auto tai vaurio). Laske loppu uudelleen kirjaa ajetut stintit taktiikkaan, jolloin poikkeama poistuu. */
    function planDev(num) { const q = St().config?.plan?.cars?.[num] || {}, P = pastStints(num); if (!q.stints?.length || !P.length) return null;
      const M = planMap(num, P); for (let i = P.length - 1; i >= 0; i--) { const pl = M.pi[i] ? +q.stints[M.pi[i] - 1] : null; if (pl == null && M.pi[i] == null) return { n: P[i].n, laps: P[i].laps, pl: 0, extra: true, shift: M.shift }; if (pl > 0 && Math.abs(P[i].laps - pl) >= 2) return { n: P[i].n, laps: P[i].laps, pl, shift: M.shift } }
      return null }
    /* Fuel target: kulutus, jolla bensa (miinus varabensa) riittää suunniteltuun pittiin, ja kierrosta pidempään (+1).
       Matka lasketaan kierroksen osina (sijainti kierroksella), joten tavoite päivittyy tasaisesti kierroksen aikana. */
    /* Fuel target: kulutus, jolla bensa (miinus varabensa) riittää suunniteltuun pittiin / kierroksen pidempään.
       Sijainti ja bensa samasta Bridgen lukemasta (ei ennustusta päivitysten välissä: aiheutti sahausta). Suunniteltu pittikierros
       ei heilu: ±1 kierroksen muutos otetaan käyttöön vasta, kun se on pysynyt 45 s. */
    const FTL = {};
    function fuelTarget(num) { const S = St(), c = S.cars?.[num]; if (!c || c.fuel == null || c.field || c.onPit || S.session?.state >= 6) return null;
      const cp = carP(num), cur = (buildPlan(num).rows || []).find(x => x.cur); if (!cur || !(cur.laps > 0)) return null;
      let lap = (c.laps || 0) + cur.laps; const now = Sorsa.now(), L = FTL[num];
      if (L && Math.abs(L.lap - lap) === 1 && (L.cand !== lap || now - L.t < 45)) { if (L.cand !== lap) { L.cand = lap; L.t = now } lap = L.lap }
      else FTL[num] = { lap, cand: lap, t: now };
      const pct = c.pct != null ? Math.min(0.999, Math.max(0, c.pct)) : 0;
      const dist = Math.max(0.05, lap - (c.laps || 0) - pct), use = Math.max(0, c.fuel - cp.res), fpl = cp.now, t1 = use / (dist + 1);
      /* 3.38: t0 = raja (suurin kulutus, jolla suunniteltuun pittiin pääsee), aim = taktiikan tavoite, jos se on rajaa pienempi. Viimeisessä stintissä tavoitteesta ei ole enää hyötyä.
         state: must = kulutus yli rajan, aim = raja riittää mutta tavoite ylittyy, ok. need = raja on alle tavallisen kulutuksen (säästö on pakollinen). */
      const t0 = use / dist, sf = cur.isLast ? null : liftOf(num), lift = !!sf && sf < t0 - 0.005, aim = lift ? sf : null, must = cp.fpl > t0 * 1.002, state = fpl > t0 * 1.002 ? 'must' : aim && fpl > aim * 1.002 ? 'aim' : 'ok';
      const fuelLaps = fpl > 0 ? use / Math.max(fpl, cp.fpl) : null, noSaveLap = fuelLaps != null ? Math.floor((c.laps || 0) + pct + fuelLaps) : null;
      return { lap, lift, aim, must, state, meas: !Sorsa.ownVal(S, num, 'fpl') || !!Sorsa.measured(S, num)?.fpl, last: !!cur.isLast, res: cp.res, fuel: c.fuel, cur: fpl, t0, t1, ok0: t0 >= fpl * 0.85, ok1: t1 >= fpl * 0.85, save0: fpl - t0, save1: fpl - t1,
        dist, surplus: fpl > 0 ? use - fpl * dist : null, plenty: fpl > 0 && dist < 1.5 && use - fpl * dist > fpl * 0.25,   // viimeisellä kierroksella ylimääräistä
        beyond: noSaveLap != null && noSaveLap < lap, noSaveLap } }
    /* Pittihälytys: montako kierrosta bensa riittää (1 = pittiin tällä kierroksella). Suunniteltu pitti voittaa, kun kulutus riittää sinne (2 % vara). */
    function fuelCall(num) { const S = St(), c = S.cars?.[num]; if (!c || c.onPit || !isRace()) return null; const n = Sorsa.fuelCall(S, c, carP(num).now); if (n == null) return null;
      let t = null; try { t = fuelTarget(num) } catch (e) { } if (!t || !(t.cur > 0) || t.t0 < t.cur * 0.98) return n; return t.last ? null : Math.max(n, t.lap - (c.laps || 0)) }
    function pastStints(num) {
      if (preRace()) return [];
      const S = St(), T = timing(num), ov = S.config?.plan?.cars?.[num]?.over || {}, pick = anchorer(ov);
      let E = Object.values(S.pits?.[num] || {}).filter(e => e && e.stintLaps > 0).sort((a, b) => a.lap - b.lap);
      if (!E.length) E = fieldStints(num);   // autolla ei omaa Bridgeä: pitit kentän pysähdyksistä (johtava Bridge kirjaa kaikki autot)
      let prevEnd = T.start;
      return E.map((e, i) => { const by = lapsByDriver(num, e.stintStart, e.lap), d = Object.entries(by).sort((a, b) => b[1] - a[1])[0]?.[0] || '–', n = i + 1;
        const st = prevEnd, en = e.tod != null ? e.tod : null; prevEnd = en;
        const el = st != null ? st - T.start : null, a = el != null ? pick(el, (en != null ? en - st : 3600), 's') : null, o = ov[n] && ov[n].el == null ? ov[n] : {};
        return { n, d, laps: e.stintLaps, from: e.stintStart, to: e.lap, tod: st, end: en, spot: a?.s || o.s || spotAuto(num, st ?? T.start), tyre: changedAt(num, e).length > 0, tmask: changedAt(num, e).reduce((m, k) => m | 1 << CORN.indexOf(k), 0), past: true, man: !!(a?.s || o.s) } });
    }
    /* Stint plan kellosta: stintit lisätään, kunnes kisan aika loppuu (pitit mukaan lukien). Taktiikka (Plannerista) antaa stinttien pituudet ja renkaat;
       pituutta noudatetaan, jos bensa riittää enintään 15 % säästäen. Pieni vaje (enintään 2 krs) lopussa näytetään säästötavoitteena, ei pittinä.
       Kuskikierto: Asetusten kuskilista, stinttejä per vuoro, ajorajat; käsin valitut kuskit voittavat. */
    function buildPlan(num, lens, depth = 0) {   // lens: stinttien todelliset pituudet edellisestä laskentakierroksesta (viimeinen stintti voi pidentyä, kun lyhyt loppu yhdistetään)
      const S = St(), cfg = S.config.cars[num], T = timing(num), pre = T.pre, c = pre ? {} : carNowOf(num), P = S.config?.plan || {}, q = P.cars?.[num] || {}, ov = q.over || {};
      const r = rotation(num), order = roster(num), per = q.per || 2, { lt, sl } = T, cp = carP(num), fpl = cp.fpl, tl = tyreLimit(num), pick = anchorer(ov), sfT = liftOf(num), use = l => l * fpl + cp.res > cp.tank + 1e-6 || !sfT || fpl <= sfT ? fpl : Math.max(sfT, Math.min(cp.now, fpl));   // use: kulutus, jolla stintin tankkaus lasketaan
      const past = pastStints(num), lastEnd = past.length ? past[past.length - 1].end : T.start, raceEnd = T.tod0 + Math.max(0, T.remain);
      let lap = c.laps || 0;
      const tot = { ...r.tot }; let cur = r.cur === '–' ? (order[0] || '–') : r.cur, cons = r.cons, block = pre ? 0 : Math.max(1, Math.ceil(cons / sl));
      const fixed = Sorsa.mandatoryStop(R(), ruleCls(num)), { model } = pre ? { model: {} } : fitWear(num);
      const rem = pre ? { LF: 100, RF: 100, LR: 100, RR: 100 } : remNowOf(num, model);
      /* Laskenta alkaa meneillään olevan kierroksen alusta: p = kierroksesta jo ajettu osa. Bensa ja aika palautetaan kierroksen alkuun
         (bensa + p kierroksen kulutus, aika − p kierrosta), jolloin pittikierros, tankkaus ja minuutit eivät heilu kierroksen aikana. */
      const p = pre || c.pct == null ? 0 : Math.min(0.999, Math.max(0, c.pct));
      const PM = pre ? { next: 1, pi: [] } : planMap(num, past); past.forEach((x, i) => x.pi = PM.pi[i]);
      const rows = []; let n = past.length + 1, m = PM.next, first = true, t = T.tod0 - p * lt;
      const canDo = (d, l) => (!isFinite(r.lc) || ((d === cur ? cons : 0) + l <= r.lc)) && (!isFinite(r.lt) || ((tot[d] || 0) + l <= r.lt));
      while (rows.length < 80) {
        const live = first && !pre && (c.fuel != null || !!c.field), fuelNow = !live ? cp.tank : c.fuel != null ? c.fuel + p * cp.now : Math.max(0, cp.tank - (c.stint || 0) * fpl), fuelLaps = Math.max(0, Math.floor((fuelNow - cp.res) / fpl + 1e-9)), saveLaps = Math.max(1, live && c.fuel != null ? Math.floor(p + c.fuel / (fpl * 0.85) + 1e-9) : Math.floor(fuelNow / (fpl * 0.85) + 1e-9));
        const toEnd = Math.max(1, Math.ceil((raceEnd - t) / lt - 1e-9));   // kierroksia maaliin: maaliviiva ylitetään ajan loputtua
        const pl = +(q.stints?.[m - 1]) || 0, plRem = pl && live ? Math.max(1, pl - (c.stint || 0)) : pl;   // taktiikan stintin pituus (nykyisestä stintistä jäljellä oleva osa)
        const tacLast = !pl && q.stints?.length && m - 1 >= q.stints.length;   // taktiikan viimeinen stintti (loput): maaliin, jos bensa riittää säästäen
        const want = Math.max(1, plRem ? Math.min(plRem, saveLaps) : tacLast ? saveLaps : (live ? Math.max(1, fuelLaps) : sl));
        /* lyhyt loppustintti yhdistetään; taktiikan oma stintti vain, jos bensa riittää ilman säästöä (optimi on jo päättänyt säästöstä) */
        let laps, isLast = false;
        if (want >= toEnd || (toEnd - want <= 2 && toEnd <= (pl ? fuelLaps : saveLaps))) { laps = toEnd; isLast = true } else laps = want;
        const save = laps > fuelLaps && fuelLaps > 0 ? (live && c.fuel != null ? Math.max(0, c.fuel - cp.res) / Math.max(0.05, laps - p) : Math.max(0, fuelNow - cp.res) / laps) : null;   // tavoitekulutus, kun stintti vaatii säästöä (varabensa jää tankkiin, sama luku kuin Fuel target)
        const short = !isLast && plRem > want ? pl : null;   // bensa ei riitä suunniteltuun edes säästäen: varoitetaan, ei lyhennetä hiljaa
        const st = first && !pre ? (lastEnd ?? t - (c.stint || 0) * lt) : t, en = t + laps * lt, el = Math.round(st - T.start), dur = en - st;
        const aD = pick(el, dur, 'd'), aS = pick(el, dur, 's'), lg = ov[n] && ov[n].el == null ? ov[n] : {}, manD = aD?.d || lg.d || null, manS = aS?.s || lg.s || null;
        let d = cur;const cons0 = cons, block0 = block;
        const shortEnd = isLast && laps <= Math.max(3, Math.round(sl * 0.15));   // lyhyt loppustintti (splash): sama kuski jatkaa
        if (!first && !shortEnd && (block >= per || !canDo(cur, laps))) { let i = order.indexOf(cur), tries = 0; do { i = (i + 1) % Math.max(1, order.length); d = order[i]; tries++ } while (order.length && !canDo(d, laps) && tries <= order.length); if (d !== cur) { cons = 0; block = 0 } }
        const pd = q.drivers?.[m - 1];   // vanha Planner-siirto (kuskit stinteittäin)
        if (!first && !manD && pd && pd !== d) { if (pd !== cur) { cons = 0; block = 0 } else { cons = cons0; block = block0 } d = pd }
        if ((!first || pre) && manD && manD !== d) { if (manD !== cur) { cons = 0; block = 0 } else { cons = cons0; block = block0 } d = manD }   // sama kuski jatkaa: peräkkäiset kierrokset eivät nollaudu
        const warn = !canDo(d, laps) ? (isFinite(r.lc) && (d === cur ? cons : 0) + laps > r.lc ? 'peräkkäinen raja' : 'kokonaisraja') : '';
        const Tc = fcTemp(t + laps * lt / 2) ?? 25;
        CORN.forEach(k => rem[k] -= (model[k] ? (model[k].a[d] ?? model[k].a0) + (model[k].b || 0) * (Tc - model[k].Tm) : 0) * laps);
        /* oletus ilman taktiikkaa: vaihdetaan vain renkaat, jotka eivät kestä seuraavaa stinttiä (esim. vain vasemmat) */
        const nl = Math.min(+(q.stints?.[m]) || sl, Math.max(1, toEnd - laps)), autoMask = isLast ? 0 : fixed ? 15 : CORN.reduce((m, k, i) => m | (rem[k] - (model[k]?.a0 || 0) * nl < tl ? 1 << i : 0), 0), autoTyre = autoMask > 0;
        const planTyre = !isLast && q.tyres?.[m - 1] != null ? !!q.tyres[m - 1] : null, defTyre = planTyre ?? autoTyre, ot = ov[m]?.t;
        const tyre = ot != null ? !!ot : defTyre, pm = +(q.tmask?.[m - 1]) || 0, defMask = !defTyre ? 0 : fixed ? 15 : planTyre ? (pm > 0 ? pm : 15) : autoMask, tmask = !tyre ? 0 : typeof ot === 'number' ? ot & 15 : ot === true ? 15 : defMask;   // taktiikan rengasvalinta (mitkä renkaat)
        rows.push({ n, pi: m, short, d, laps, save, tmask, done: first && !pre ? (c.stint || 0) : 0, from: lap, to: lap + laps, tod: st, end: en, el, kd: aD?.k || null, ks: aS?.k || null, spot: manS || spotAuto(num, st), spotMan: !!manS, drvMan: (!first || pre) && !!manD, tyre, autoTyre: defTyre, autoMask: defMask, tyreMan: ot != null, warn, cur: first && !pre, isLast });
        tot[d] = (tot[d] || 0) + laps; cons = (d === cur ? cons : 0) + laps; cur = d; block++;
        CORN.forEach((k, i) => { if (tmask & (1 << i)) rem[k] = 100 });
        lap += laps; if (isLast) break;
        const plN = +(q.stints?.[m]) || 0, nextLen = lens?.[rows.length] ?? Math.min(plN || sl, Math.max(1, toEnd - laps));   // seuraavan stintin pituus: taktiikka tai täysi tankki, enintään maaliin
        rows[rows.length - 1].nl = nextLen;
        const left = Math.max(0, fuelNow - laps * (live ? cp.now : use(laps))), need = Math.min(cp.tank, Math.ceil((nextLen * use(nextLen) + cp.res) * 10 - 1e-6) / 10);
        const litT = !live && pl && laps === pl && plN === nextLen && q.lit?.[m - 1] != null ? Math.max(0, Math.min(cp.tank, +q.lit[m - 1])) : null;   // taktiikan tankkaus (sama kuin Plannerissa), kun stintti on taktiikan mukainen
        const pf = fixed ? cp.tank - left : litT ?? Math.max(0, need - left); rows[rows.length - 1].pitFuel = pf; rows[rows.length - 1].need = need;   // tankkaus tämän stintin lopun pitissä
        t = en + pitTime(num, pf, tmask); n++; m++; first = false;   // tankkaus: täysi pitti = tankki täyteen, muuten seuraavan stintin tarve
      }
      const act = rows.map(x => x.laps); if (depth < 3 && rows.some((x, i) => x.nl != null && i + 1 < act.length && x.nl !== act[i + 1])) return buildPlan(num, act, depth + 1);
      const orphan = pick.left('d').filter(a => a.el > (pre ? -60 : T.elapsed0));   // tulevat käsin valitut kuskit, joiden kellonaikaan ei enää osu stinttiä
      return { rows: [...past, ...rows], tot, r, order, sl, lt, orphan };
    }
    /* Seuraava kuski suunnitelmasta (Sorsa Driver): nykyistä stinttiä seuraava stintti. */
    function nextDriver(num) { try { const rows = buildPlan(num).rows, i = rows.findIndex(x => x.cur), nx = i >= 0 ? rows[i + 1] : rows.find(x => !x.past); return nx ? { d: nx.d, tod: nx.tod, n: nx.n } : null } catch (e) { return null } }

    /* Seuraava pitti (Pitwallin kortti ja Sorsa Driver): kaikki samasta stint planista, jota tiimi seuraa.
       lap = pittikierros (kierros, jonka lopussa ajetaan varikolle), inLaps/min = kierroksia ja minuutteja siihen,
       fuel = tankattava määrä (finish = riittää maaliin), tyres = vaihdettavat renkaat ([] = ei vaihdeta),
       next = seuraava kuski (change = vaihtuuko), turn = nykyisen kuskin vuoroa jäljellä (kierrokset ja minuutit). */
    function nextPit(num) {
      try {
        const S = St(); if (!S.config?.cars?.[num] || preRace() || S.session?.state >= 6) return null;   // 6 = jäähdyttely: kisa on ohi
        const P = buildPlan(num), rows = P.rows, i = rows.findIndex(x => x.cur); if (i < 0) return null;
        const cur = rows[i], nx = rows[i + 1], T = timing(num), c = carNowOf(num), now = c.laps || 0;
        if (cur.isLast || !nx) return { finish: true, lap: cur.to, inLaps: Math.max(0, cur.to - now), min: Math.max(0, (cur.end - T.tod0) / 60), d: cur.d };
        let k = i; while (k + 1 < rows.length && rows[k + 1].d === cur.d) k++;   // nykyisen kuskin vuoro jatkuu, kunnes kuski vaihtuu
        const turnEnd = rows[k];
        const inPit = !!c.onPit;   // varikolla: tankattava määrä nykyisestä bensasta seuraavaan stinttiin
        return { lap: cur.to, inLaps: Math.max(0, cur.to - now), min: Math.max(0, (cur.end - T.tod0) / 60), tod: cur.end, inPit, est: !!c.fuelEst || !!c.field,
          fuel: inPit && c.fuel != null && cur.need != null ? Math.max(0, cur.need - c.fuel) : cur.pitFuel ?? null, res: nx.isLast ? carP(num).res || 0 : 0, finish: !!nx.isLast, tyres: cur.tyre ? CORN.filter((k2, j) => (cur.tmask || 15) & (1 << j)) : [],
          d: cur.d, next: nx.d, change: nx.d !== cur.d, save: cur.save, need: cur.need, nextTo: nx.to,
          turn: { laps: Math.max(0, turnEnd.to - now), min: Math.max(0, (turnEnd.end - T.tod0) / 60), last: turnEnd.isLast } };
      } catch (e) { return null }
    }
    /* 3.21: pitin tarkistus. Ennen pittiä (enintään 2 krs): vastaako iRacingin black boxiin tilattu bensa ja rengasvaihto stint plania.
       PitSvFuel = lisättävät litrat (rajautuu tankkiin), PitSvFlags: 1 LF, 2 RF, 4 LR, 8 RR, 16 bensa, 64 fast repair. */
    function pitCheck(num, np) {
      const S = St(), c = S.cars?.[num], p = np || nextPit(num); if (!c || c.svF == null || c.onPit || !p || p.fuel == null || p.inPit || p.inLaps > 2 || p.est) return null;
      if (Sorsa.KEY && Sorsa.now() - (c.ts || 0) > 60) return null;
      const cp = carP(num), fpl = cp.fpl || c.fpl || 0, bits = c.svB || 0, tank = c.tank || cp.tank, left = Math.max(0, (p.need ?? 0) - p.fuel), on = !!(bits & 16), l = v => Math.ceil(v - 0.05) + ' l';
      const eff = on ? Math.min(c.svF, tank > 0 ? Math.max(0, tank - left) : c.svF) : 0, plan = p.fuel, have = CORN.filter((k, i) => bits & (1 << i)), W = [];
      const ty = a => !a.length ? 'ei renkaita' : a.length === 4 ? '4 rengasta' : a.join(' ');
      if (plan > 1 && !on) W.push({ lv: 3, k: 'fuel', t: `bensaa ei ole tilattu, suunnitelma ${l(plan)}` });
      else if (eff < plan - 1) W.push({ lv: 3, k: 'fuel', t: `bensaa tilattu ${l(eff)}, suunnitelma ${l(plan)}` });
      else if (eff > plan + Math.max(2, fpl * 0.25)) W.push({ lv: 2, k: 'fuel', t: `bensaa tilattu ${c.svF > eff + 1 ? 'täyteen, ' : ''}${l(eff)}, suunnitelma ${l(plan)} (pitti pitenee)` });
      if (have.join() !== p.tyres.join()) W.push({ lv: 2, k: 'tyre', t: `renkaat: tilattu ${ty(have)}, suunnitelma ${ty(p.tyres)}` });
      return { inLaps: p.inLaps, W, ord: `${!on ? 'ei bensaa' : c.svF > eff + 1 ? `täyteen (~${l(eff)})` : l(eff)} · ${ty(have)}` };
    }
    /* 3.21: korjaus varikolla. Pakollinen on ajettava loppuun, valinnaisen voi jättää kesken: paljonko se maksaa ja mihin sijaan palataan. */
    function repair(num) {
      const S = St(), c = S.cars?.[num]; if (!c || !c.onPit || !(c.rep > 0 || c.opt > 0) || S.session?.state >= 6 || Sorsa.KEY && Sorsa.now() - (c.ts || 0) > 60) return null;
      const rep = c.rep || 0, opt = c.opt || 0, T = timing(num), lt = carP(num).lt, n = isRace() && lt > 0 ? Math.floor(Math.max(0, T.remain) / lt) : null, sc = Sorsa.pitState(S).sc;
      const at = t => isRace() && !sc ? Sorsa.rejoin(S, num, { t }, 0) : null;
      return { rep, opt, fr: c.frA, frOn: !!((c.svB || 0) & 64), now: at(rep), full: opt > 0 ? at(rep + opt) : null, be: opt > 0 && n > 0 ? opt / n : null, n };
    }
    /* 3.21: paluusija, jos pitataan tämän, seuraavan tai sitä seuraavan kierroksen lopussa. Vain kierrokset, joihin bensa riittää. */
    function rejoins(num) {
      const S = St(), c = carNowOf(num), T = timing(num); if (!isRace() || preRace() || S.session?.state >= 5 || !c || c.onPit || c.laps == null) return null;
      if (Sorsa.pitState(S).sc) return { sc: true };
      const p = nextPit(num); if (!p || p.fuel == null || p.need == null) return null;
      const cp = carP(num), fpl = cp.now || c.fpl || 0, f = Sorsa.lapFrac(c), out = [];
      for (let n = 0; n < 3; n++) { const left = c.fuel != null && fpl > 0 ? c.fuel - (1 - f + n) * fpl : null; if (left != null && left < 0) break;
        if ((1 - f + n) * cp.lt > T.remain) break;
        const lit = left != null ? Math.max(0, p.need - left) : p.fuel, r = Sorsa.rejoin(S, num, n, pitTime(num, lit, p.tyres.length ? CORN.reduce((m, k, i) => m | (p.tyres.includes(k) ? 1 << i : 0), 0) : 0)); if (r) out.push({ n, lap: c.laps + 1 + n, ...r }) }
      return out.length ? { L: out, inLaps: p.inLaps } : null;
    }
    /* Pitin jälkeen (2 kierrosta): riittikö tankkaus suunnitelmaan ja kirjattiinko kuskinvaihto. Suunnitelma jää selaimen muistiin varikolle ajettaessa. */
    const PK = 'sorsa-pitplan-' + (Sorsa.KEY || 'demo'); let PPL = null;
    function pitReport(num) {
      const S = St(), c = S.cars?.[num]; if (!c || c.laps == null || !isRace()) return null;
      if (!PPL) { try { PPL = JSON.parse(localStorage.getItem(PK) || '{}') || {} } catch (e) { PPL = {} } }
      const o = PPL[num], sn = S.session?.sn ?? 0, save = v => { PPL[num] = v; try { localStorage.setItem(PK, JSON.stringify(PPL)) } catch (e) { } };
      if (c.onPit) {
        if (o && o.sn === sn && o.pit && c.laps - o.lap <= 1) return null;               // suunnitelma jäädytetään, kun auto tulee varikolle
        const p = nextPit(num); if (p && p.need != null && !p.est) save({ sn, lap: c.laps, pit: 1, need: p.need, to: Sorsa.lapFrac(c) >= 0.5 ? p.nextTo : c.laps + p.nextTo - p.lap, next: p.next, d: p.d, change: p.change });
        return null;
      }
      if (!o || o.sn !== sn || !o.pit || c.laps - o.lap > 3 || c.laps < o.lap || c.fuel == null || c.fuelEst) return null;
      const cp = carP(num), fpl = cp.now || c.fpl; if (!(fpl > 0)) return null;
      const reach = c.laps + Math.floor(Sorsa.lapFrac(c) + c.fuel / fpl + 1e-6), W = [], sw = swapsOf(num), last = sw[sw.length - 1], who = last?.name || '';
      const L0 = o.to - o.lap, req = (c.fuel - cp.res) / Math.max(0.05, o.to - c.laps - Sorsa.lapFrac(c)); if (o.to != null && reach < o.to && req < 0.985 * Math.min(fpl, L0 > 0 ? (cp.tank - cp.res) / L0 : fpl)) W.push({ lv: 2, k: 'fuel', t: `tankattu bensa riittää krs ${reach} asti, suunnitelma ${o.to}` });
      if (o.change && who !== o.next && !(last && last.lap >= o.lap - 1)) W.push({ lv: 2, k: 'drv', t: `kuskinvaihto kirjaamatta, suunnitelmassa ${o.next}` });
      return { lap: o.lap, W, t: `bensa riittää krs ${reach} asti (suunnitelma ${o.to ?? '–'}) · kuski ${who || '–'}` };
    }
    /* Kuskien vuorolista: ajettu aika, seuraava vuoro ja lepo ennen sitä. */
    function rota(num, plan, chip) {
      const S = St(), T = timing(num), now = T.pre ? T.start - 1 : T.tod0, rows = plan.rows.filter(x => x.tod != null && x.end != null), D = [...new Set([...roster(num), ...rows.map(x => x.d)])].filter(d => d && d !== '–');
      if (!D.length || !rows.length) return '';
      const dur = s => { s = Math.max(0, s); return Math.floor(s / 3600) + ' h ' + String(Math.round(s / 60) % 60).padStart(2, '0') + ' min' };
      const r0 = T.pre ? null : rotation(num);
      const tr = D.map(d => { const mine = rows.filter(x => x.d === d); let driven = 0; if (r0) driven = (r0.tot[d] || 0) * T.lt; else mine.forEach(x => { driven += Math.max(0, Math.min(x.end, now) - x.tod) });
        const curr = mine.find(x => x.tod <= now && x.end > now), next = mine.find(x => x.tod > now && x !== curr), prev = next ? mine.filter(x => x.end <= next.tod).slice(-1)[0] : null;
        const restFrom = prev ? Math.max(prev.end, now) : now, rest = next ? next.tod - restFrom : null;
        return `<tr><td class="l">${chip(d)}</td><td>${dur(driven)}</td><td>${curr ? '<b>ajaa nyt</b>' : next ? tm(next.tod) : '–'}</td><td>${rest != null && !curr ? dur(rest) : '–'}</td></tr>` }).join('');
      return `<div class="scroll"><table class="t" style="margin-top:6px;font-size:13px"><thead><tr><th class="l">Kuski</th><th>Ajettu</th><th>Seuraava vuoro</th><th>Lepoa ennen</th></tr></thead><tbody>${tr}</tbody></table></div>`;
    }
    /* Optimin seuraava pitti lyhyesti Laske loppu uudelleen -napin viereen: kannattaako painaa */
    function optShort(num) {
      optLine(num); const d = OPTD[num], L = St().cars[num]?.laps || 0; if (!d) return ''; if (!d.Ls.length) return 'optimi: ei pittejä';
      const o = L + d.first, n = nextPit(num), pl = n && !(n.finish && n.fuel == null) ? n.lap : null, np = buildPlan(num).rows.filter(x => !x.past && !x.isLast).length;
      return `optimi: pitti krs ${o}${pl != null && pl !== o ? ` (suunnitelma ${pl})` : ''}, ${d.Ls.length} ${d.Ls.length === 1 ? 'pitti' : 'pittiä'}${np !== d.Ls.length ? ` (suunnitelma ${np})` : ''}${(s => s ? `, säästö enintään ${Sorsa.dec(s, 1)} %` : '')(optSave(d, carP(num), d.fuel || 0))}${d.lift && Math.abs((liftOf(num) || 0) - d.lift.fpl) > 0.03 ? `, tavoite ${Sorsa.dec(d.lift.fpl, 2)} l/krs` : ''}${(g => g > 5 ? `, noin ${Math.round(g)} s nopeampi` : '')(optGain(num))}`;
    }
    /* Optimi maaliin (dynaaminen ohjelmointi) nykytilasta: pittien ajoitus ja renkaat. Rengasraja ja pakolliset pitit samat kuin Plannerissa. */
    const OPTC = {};
    /* Bensansäästön hinta ja tankin paino samoista arvoista kuin Plannerissa (auton profiili, muuten automalli). Ilman hintaa säästöä ei käytetä. */
    function saveProf(num) {
      const q = St().config?.planner?.[num] || {}, v = q.v || modelProf(num).p || {}, n = k => { const x = parseFloat(String(v[k] ?? '').replace(',', '.')); return isFinite(x) && x > 0 ? x : 0 };
      return { cl: n('clp'), cl2: n('cl2p') || n('clp'), free: n('sfp') / 100, svt: String(v.svt ?? '').trim() === '' ? null : Math.min(0.15, n('svt') / 100), fs: n('fsp'), off: q.F?.save === false, on: n('clp') > 0 && q.F?.save !== false };
    }
    /* suurin säästö (%), jonka optimin stintit vaativat */
    const optSave = (d, cp, fuel) => { let left = fuel, mx = 0; [...d.Ls, d.last].forEach((L, i) => { const st = i ? cp.tank : left, av = Math.max(0, st - cp.res); if (L * cp.fpl > av + 1e-6) mx = Math.max(mx, (1 - av / (L * cp.fpl)) * 100) }); return mx > 0.5 ? mx : 0 };
    function optLine(num) {
      const S = St(); if (!window.SorsaModels?.dpStints || !isRace() || preRace()) return ''; const c = S.cars[num] || {}, cp = carP(num), T = timing(num); if (c.fuel == null || !(cp.fpl > 0) || !(cp.tank > 0)) return '';
      /* laskenta kierroksen alusta, kuten stint planissa: tulos ei riipu siitä, missä kohdassa kierrosta auto on */
      const pct = c.pct != null ? Math.min(0.999, Math.max(0, c.pct)) : 0, fuel = c.fuel + pct * cp.now;
      const laps = pits => Math.max(1, Math.ceil((Math.max(0, T.remain) - pits) / cp.lt + pct - 1e-9)), N = Math.ceil(Math.max(0, T.remain) / cp.lt + pct - 1e-9); if (N < 1) return '';
      const tl = tyreLimit(num), mp = Math.max(0, mandPits(num) - pitsDone(num));
      const key = `${wearK(num)}|${c.laps}|${Math.round(fuel * 2)}|${N}|${cp.tank}|${Math.round(cp.fpl * 100)}|${tl}|${mp}|${JSON.stringify(saveProf(num))}|${liftOf(num) || ''}`; if (OPTC[num]?.key === key) return OPTC[num].html;
      const { model } = fitWear(num), rate = Math.max(0, ...CORN.map(k => model[k]?.a0 || 0));
      const rem = remNowOf(num, model), remNow = Math.min(...CORN.map(k => rem[k]));
      const memo = new Map(), pc = (lit, t) => { const k = lit.toFixed(2) + '|' + (+t); let v = memo.get(k); if (v == null) { v = pitTime(num, lit, t); memo.set(k, v) } return v };
      /* 3.38: pittien aika vähentää kierroksia, joten kierrosmäärä haetaan uudelleen, kunnes se täsmää */
      const calc = n => optCalc(num, { N: n, cp, fuel, tl, mp, model, rate, rem, remNow, pc }); let d = calc(N), n = N; for (let i = 0; i < 5 && d; i++) { const n2 = laps(d.pit); if (n2 === n) break; const e = calc(n2); if (!e) break; const up = n2 > n; d = e; n = n2; if (up) break }
      if (d) d.fuel = fuel; OPTD[num] = d;
      const html = !d ? '' : !d.Ls.length ? `<div class="mute" style="font-size:13px">Optimi maaliin: ei pittejä</div>` :
        `<div class="mute" style="font-size:13px">Optimi maaliin: pitti krs <b>${(c.laps || 0) + d.first}</b> (${d.first} krs päästä), ${d.Ls.length} ${d.Ls.length === 1 ? 'pitti' : 'pittiä'}, stintit ${[...d.Ls, d.last].join(' + ')}${(s => s ? `, vaatii säästöä enintään ${Sorsa.dec(s, 1)} %` : '')(optSave(d, cp, fuel))}${d.ms.some(Boolean) ? ` · renkaat: ${d.ms.map((m, i) => m ? `pitti ${i + 1} ${tyName(m)}` : null).filter(Boolean).join(', ')}` : ''}</div>`;
      OPTC[num] = { key, html }; return html;
    }
    const liftOf = num => { const x = +St().config?.plan?.cars?.[num]?.sf; return x > 0 ? x : null };
    /* Tavoite joka kierrokselle: käsin annettu (Plannerin nostelutavoite) tai pakollinen säästö + pieni vara. gain = vaikutus maaliin sekunteina (lyhyempi tankkaus ja kevyempi auto − säästön hinta). */
    function liftFor(num, d, { cp, fuel, f0, price, wpl, pc, fs, on, svt }) {
      if (!on || !d.Ls.length || svt === 0) return null; const all = [...d.Ls, d.last], N = all.reduce((a, b) => a + b, 0);
      const cost = s => { const f = f0 * (1 - s); let left = fuel - all[0] * f, x = N * price(s);
        for (let i = 1; i < all.length; i++) { const l = Math.max(0, Math.min(cp.tank, fs ? cp.tank : all[i] * f + cp.res) - Math.max(0, left)); x += pc(l, fs ? 15 : d.ms[i - 1] || 0) + wpl * all[i] * (Math.max(0, left) + l - all[i] * f / 2); left = Math.max(0, left) + l - all[i] * f } return x };
      const s = svt > 0 ? svt : SorsaModels.autoLift(all, f0, cp.tank - cp.res); return s > 0 ? { s, gain: cost(0) - cost(s), hand: svt > 0, fpl: +(f0 * (1 - s)).toFixed(f0 < 6 ? 3 : 2) } : null;
    }
    function optCalc(num, { N, cp, fuel, tl, mp, model, rate, rem, remNow, pc }) {
      const fs = Sorsa.mandatoryStop(R(), ruleCls(num)), K = wearK(num), rv = CORN.map(k => model[k]?.a0 || 0), rm = rv.reduce((a, b) => a + b, 0) / 4;
      const sp = saveProf(num), f = cp.fpl, f0 = f, price = SorsaModels.savePrice({ cl: sp.cl * cp.lt / 100, cl2: sp.cl2 * cp.lt / 100, free: sp.free, tl: (cp.tank - cp.res) / f0 }), wpl = sp.fs / 100 * cp.lt / cp.tank;
      /* tankin paino ja säästökierrosten hinta, sama kaava kuin Plannerissa */
      const fuelCost = (st, L) => { const av = Math.max(0, st - cp.res) / f, rate = L > av ? Math.max(0, st - cp.res) / L : f; let x = 0; for (let j = 0; j < L; j++) x += Math.max(0, st - (j + .5) * rate); return wpl * x + (L > av ? L * (price(1 - rate / f0) - price(1 - f / f0)) : 0) };
      const O = { N, fpl: f, tank: cp.tank, mp, fs, fuel0: fuel, age0: rate > 0 ? Math.max(0, Math.round((100 - remNow) / rate)) : 0,
        pitCost: pc, tyreOk: (a, L) => !(rate > 0) || 100 - rate * (a + L) >= tl, tyreCost: K > 0 ? (a, L) => K * rm * (a * L + L * L / 2) : null };
      const d = SorsaModels.dpStints({ ...O, res: cp.res, save: sp.on ? 0.85 : 1, fuelCost }) || SorsaModels.dpStints({ ...O, res: 0 });   // tankki melkein tyhjä: varabensa käyttöön
      /* mitkä renkaat: esim. vain vasemmat, kun oikeat kestävät pidempään */
      if (d && d.Ls.length && !fs && rate > 0) {
        const solve = all => { let left = fuel - all[0] * cp.fpl; const lit = []; let fc = fuelCost(fuel, all[0]); for (let i = 1; i < all.length; i++) { const l = Math.max(0, Math.min(cp.tank, all[i] * cp.fpl + cp.res) - Math.max(0, left)); lit.push(l); fc += fuelCost(Math.max(0, left) + l, all[i]); left = Math.max(0, left) + l - all[i] * cp.fpl }
          const T = SorsaModels.tyreMasks({ L: all, rem: CORN.map(k => rem[k]), rate: rv, tl, K, cost: (i, m) => pc(lit[i], m), ms: all.length === d.ms.length + 1 ? d.ms : null }); return { all, ...T, cost: T.cost + fc } };
        /* stinttien pituudet: optimi neljän renkaan vaihdoilla ja täydet tankit, kumpi on renkaittain nopeampi */
        const full = [Math.min(N, Math.max(1, Math.floor(fuel / cp.fpl + 1e-9)))]; let nl = N - full[0]; while (nl > 0) { const l = Math.min(cp.sl, nl); full.push(l); nl -= l }
        const C = [solve([...d.Ls, d.last])]; if (full.length > 1 && full.length - 1 >= mp) C.push(solve(full));
        const b = C.reduce((x, y) => y.cost < x.cost - 1e-6 ? y : x); d.Ls = b.all.slice(0, -1); d.last = b.all[b.all.length - 1]; d.first = b.all[0]; d.ms = b.ms; d.tyreBad = b.bad }
      /* saman laskennan aika mille tahansa jaolle: pitit, kuluma, tankin paino ja säästö (vertailu nykyiseen suunnitelmaan) */
      if (d) d.lift = liftFor(num, d, { cp, fuel, f0, price, wpl, pc, fs, on: sp.on, svt: sp.svt });
      if (d) { const all = [...d.Ls, d.last]; let left = fuel - all[0] * f; d.pit = 0; for (let i = 1; i < all.length; i++) { const l = Math.max(0, Math.min(cp.tank, all[i] * f + cp.res) - Math.max(0, left)); d.pit += pc(l, fs ? 15 : d.ms[i - 1] || 0); left = Math.max(0, left) + l - all[i] * f } }
      if (d) { d.N = N; d.eval = (all, ms) => { let left = fuel - all[0] * f, x = fuelCost(fuel, all[0]); const w = CORN.map(k => 100 - rem[k]), seg = L => { rv.forEach((r, c) => { x += K / 4 * (w[c] * L + r * L * L / 2); w[c] += r * L }) }; seg(all[0]);
        for (let i = 1; i < all.length; i++) { const l = Math.max(0, Math.min(cp.tank, all[i] * f + cp.res) - Math.max(0, left)); x += pc(l, fs ? 15 : ms[i - 1] || 0) + fuelCost(Math.max(0, left) + l, all[i]); left = Math.max(0, left) + l - all[i] * f; if (fs || ms[i - 1]) for (let c = 0; c < 4; c++) if (fs || ms[i - 1] & (1 << c)) w[c] = 0; seg(all[i]) }
        return x } }
      return d;
    }
    /* Kuinka monta sekuntia optimi on nykyistä suunnitelmaa nopeampi maaliin asti (null = ei laskettavissa) */
    function optGain(num) {
      optLine(num); const d = OPTD[num]; if (!d || !d.eval) return null; const R = buildPlan(num).rows.filter(x => !x.past), all = R.map(x => x.laps), ms = R.filter(x => !x.isLast).map(x => x.tmask || 0);
      const s = all.reduce((a, b) => a + b, 0); all[all.length - 1] += d.N - s; if (all[all.length - 1] < 1) return null;
      if (!saveProf(num).on && R.some(x => x.save && x.save < carP(num).fpl * 0.995)) return NaN;   // nykyinen vaatii säästöä, jonka hintaa ei tiedetä
      return d.eval(all, ms) - d.eval([...d.Ls, d.last], d.ms);
    }
    /* Laske loppu uudelleen: optimi nykytilasta taktiikaksi (stintit kisan alusta: ajetut, nykyinen kokonaisuutena, loput optimista). */
    const OPTD = {};
    function reoptPlan(num) {
      optLine(num); const d = OPTD[num]; if (!d) return null;
      const S = St(), c = S.cars[num] || {}, past = pastStints(num), stints = past.map(x => Math.round(x.laps)), tyres = past.map(x => !!x.tyre), tmask = past.map(x => x.tmask || 0);
      const sp = saveProf(num), sf = d.lift?.fpl ?? (sp.on || sp.off || sp.svt === 0 ? null : liftOf(num)); if (!d.Ls.length) return { stints, tyres, tmask, sf: null };
      stints.push((c.stint || 0) + d.Ls[0]); d.Ls.slice(1).forEach(l => stints.push(l));
      d.ms.forEach(m => { tyres.push(!!m); tmask.push(m) });
      return { stints, tyres, tmask, sf };
    }

    /* ---------- taulukko ----------
       o.editable: kuski-, spotteri- ja rengasvalinnat (Pitwall); muuten pelkkä näkymä (Plannerin esikatselu).
       o.unplan: taktiikan poisto -nappi. Puhelimessa sama suunnitelma kortteina (CSS valitsee). */
    const tyShort = m => ({ 0: '–', 15: 'Kaikki', 5: 'Vasen', 10: 'Oikea', 3: 'Etu', 12: 'Taka' })[m] || CORN.filter((k, i) => m & (1 << i)).join(' ');
    function html(nums, o = {}) {
      const S = St(), CM = colorMap(), plans = {}, noVal = {}; nums.forEach(n => { plans[n] = buildPlan(n); if (preRace() && carP(n).miss.length) { noVal[n] = 1; plans[n] = { ...plans[n], rows: [], tot: {}, orphan: [] } } });   // puuttuvista arvoista ei keksitä stinttejä
      const chip = (name, extra = '') => name && name !== '–' ? `<span class="pchip ${extra}" style="background:${CM[name] || '#ccc'}">${/bad/.test(extra) ? '⚠ ' : ''}${esc(name)}</span>` : '';
      const low = !preRace(), foot = {};   // kisassa optimi, kuskien ennusteet ja kuskitaulukko taulukon alle, jotta nykyinen stintti mahtuu ensimmäiseen ruutuun
      const head = nums.map(num => { const cfg = S.config.cars[num], q = S.config?.plan?.cars?.[num] || {}, { tot, r, sl, lt } = plans[num], dur = sl * lt, cp = carP(num), T0 = timing(num), unk = unknownDrivers(num);
        const pits = plans[num].rows.filter(x => !x.isLast).length, mp = mandPits(num);
        const tankH = `${noVal[num] ? '' : `<div class="mute" style="font-size:13px">Täysi tankki ${Math.round(dur / 60)} min (${sl} krs)${q.quali ? ` · Quali ${chip(q.quali)}` : ''}${T0.pre ? ` · ennen kisaa: alku ${klo(T0.start)}${irl(T0.start) ? ` (irl ${irl(T0.start)})` : ''}${startTod() == null ? ' (aseta kisan alku Asetuksista)' : ''}` : ''}</div>`}`,
          tacH = `<div class="mute" style="font-size:13px;margin-top:2px">${q.stints?.length ? `Taktiikka: ${esc((q.src || 'Sorsa Planner').replace(/^Sorsa Planner: /, ''))}, stintit ${q.stints.join(' + ')} krs + loput${o.unplan ? ` <button class="ghost" data-unplan="${esc(num)}" style="min-height:28px;padding:2px 8px;font-size:12px">Poista taktiikka</button>` : ''}` : 'Taktiikka: täydet tankit (valitse taktiikka Taktiikka-paneelissa)'}</div>`,
          drvH = `<div style="margin-top:4px">${roster(num).map(d => `<span style="white-space:nowrap;display:inline-block">${chip(d, isFinite(r.lt) && (tot[d] || 0) > r.lt ? 'bad' : '')}<span class="mute" style="font-size:12px;margin-right:8px" title="Ajettu nyt ja ennuste maaliin tämän suunnitelman mukaan">${T0.pre ? '' : `${(r.tot && r.tot[d]) || 0} ajettu → `}${tot[d] || 0}${isFinite(r.lt) ? '/' + r.lt : ''} krs${T0.pre ? '' : ' maaliin'}</span></span>`).join('')}</div>
        ${(q.spotters || []).length ? `<div style="margin-top:2px"><span class="mute" style="font-size:12px">Spot: </span>${q.spotters.map(x => chip(x)).join('')}</div>` : ''}
        ${rota(num, plans[num], chip)}`;
        if (low) foot[num] = `<div><h3>#${esc(num)} ${esc(cfg.crew)}</h3>${tacH}${tankH}${optLine(num)}${drvH}</div>`;
        return `<div><h3>#${esc(num)} ${esc(cfg.crew)}${effCls(num) ? ` <span class="cls">${esc(effCls(num))}</span>` : ''}</h3>
        ${liftOf(num) ? `<div style="font-size:13px">Säästötavoite <b>${Sorsa.dec(liftOf(num), 2)} l/krs</b> joka kierroksella</div>` : ''}${cp.miss.length ? `<div class="bad" style="font-size:13px">Autolta puuttuu ${cp.miss.join(', ')}: ${noVal[num] ? 'stintit näkyvät, kun arvot on syötetty Taktiikka-paneelissa ja otettu käyttöön' : 'nyt käytössä arvio kisan muista autoista tai oletus. Syötä ne Taktiikka-paneelissa'}.</div>` : ''}
        ${ruleIssues(num).map(w => `<div class="bad" style="font-size:13px">⚠ Suunnitelma on sääntöjen vastainen: ${esc(w)}. Valitse taktiikka uudelleen Taktiikka-paneelissa.</div>`).join('')}
        ${!(S.config?.raceLen > 0) && !(S.session?.len > 0 && isRace()) ? '<div class="bad" style="font-size:13px">Kisan pituus puuttuu: aseta se kohdassa Kisa → Kisan asetukset. Nyt laskettu 24 h.</div>' : ''}
        ${unk.length ? `<div class="bad" style="font-size:13px">Kuski ${unk.map(esc).join(', ')} ei ole Asetusten kuskilistassa: korjaa nimi Asetuksiin, jotta kierto ja ajorajat laskevat oikein.</div>` : ''}
        ${similarNames(num).map(([a, b]) => `<div class="bad" style="font-size:13px">Kuskilistassa lähes samat nimet: ${esc(a)} ja ${esc(b)}. Kirjoitusvirhe?</div>`).join('')}
        ${mp && pits < mp && !noVal[num] && !ruleIssues(num).length ? `<div class="bad" style="font-size:13px">Suunnitelmassa ${pits} pittiä, sääntöjen mukaan vähintään ${mp}.</div>` : ''}
        ${(sh => sh.length ? `<div class="bad" style="font-size:13px">⚠ Bensa ei riitä suunniteltuihin stintteihin: ${sh.slice(0, 3).map(s => `stintti ${s.n}: suunnitelma ${s.plan} krs, enintään ${s.can} krs säästäen`).join('; ')}${sh.length > 3 ? ` ja ${sh.length - 3} muuta` : ''}. ${T0.pre ? 'Valitse taktiikka uudelleen' : 'Laske loppu uudelleen'} tai lyhennä stinttiä.</div>` : '')(shortStints(num, plans[num].rows))}
        ${noVal[num] ? '' : drvFuel(num, plans[num].rows).map(x => `<div class="warn" style="font-size:13px">${esc(x.d)} on kuluttanut harjoituksessa ${Sorsa.dec(x.fpl, 2)} l/krs: stintti ${x.n} (${x.laps} krs) vaatii häneltä säästöä ${Sorsa.dec(x.save, 1)} %.</div>`).join('')}
        ${plans[num].orphan.map(a => `<div class="bad" style="font-size:13px">Käsin valittu kuski ${esc(a.d)} (alku ${klo(T0.start + a.el)}${irl(T0.start + a.el) ? `, irl ${irl(T0.start + a.el)}` : ''}) ei osu enää mihinkään stinttiin, koska suunnitelma siirtyi. Valitse kuski uudelleen oikeaan stinttiin${o.editable ? ` tai <button class="ghost" data-orphan="${esc(num)}" data-k="${esc(a.k)}" style="min-height:26px;padding:1px 8px;font-size:12px">poista valinta</button>` : ''}.</div>`).join('')}
        ${(dv => dv ? `<div class="warn" style="font-size:13px;margin-top:2px">Pitti ${dv.n}: ${dv.extra ? `ylimääräinen pitti ${dv.laps} krs jälkeen, ei suunnitelmassa` : `stintti ${dv.laps} krs, suunnitelmassa ${dv.pl} krs (${dv.laps > dv.pl ? '+' : ''}${dv.laps - dv.pl})`}.${dv.shift ? ` Tulevat pitit siirtyivät ${Math.abs(dv.shift)} krs ${dv.shift > 0 ? 'myöhemmäksi' : 'aiemmaksi'}; stinttien pituudet, renkaat ja kuskit pysyvät.` : ''} Loppukisa ei ole enää optimaalinen${o.editable ? ': Laske loppu uudelleen laskee sen nykytilasta' : ''}.</div>` : '')(T0.pre ? null : planDev(num))}
        ${o.editable && !o.noopt && !T0.pre && window.SorsaModels?.dpStints ? `<div style="margin:2px 0"><button class="ghost" data-reopt="${esc(num)}" style="min-height:30px;padding:2px 10px;font-size:13px" title="Korvaa loppukisan stintit optimilla nykytilasta (esim. turva-auton tai ylimääräisen pysähdyksen jälkeen)">Laske loppu uudelleen</button> <span class="mute" style="font-size:13px">${optShort(num)}</span></div>` : ''}
        ${low ? '' : tankH}${valueLine(num, o.editable)}${low ? '' : optLine(num) + tacH + drvH}</div>` }).join('');
      const maxN = Math.max(0, ...nums.map(n => plans[n].rows.length ? plans[n].rows[plans[n].rows.length - 1].n : 0));
      const sel = (num, x, f, opts, val, man) => `<select class="pc ${val ? '' : 'none'}" data-f="${f}" data-num="${esc(num)}" data-n="${x.n}" data-el="${x.el ?? ''}" data-k="${esc((f === 'd' ? x.kd : x.ks) || '')}" style="${val ? `background:${CM[val] || '#ccc'}` : ''}" aria-label="${f === 'd' ? 'Kuski' : 'Spotteri'} stintti ${x.n}" title="${man ? 'Valittu käsin' : 'Automaattinen (kierto)'}"><option value="">${man ? '↻ automaattinen' : (val ? '↻ ' : '') + esc(val || '–')}</option>${opts.map(op => `<option value="${esc(op)}" ${man && op === val ? 'selected' : ''}>${esc(op)}</option>`).join('')}</select>`;
      const stat = v => v ? `<span class="pv" style="background:${CM[v] || '#ccc'}">${esc(v)}</span>` : '';
      const cells = (num, x) => { const cfg = S.config.cars[num], q = S.config?.plan?.cars?.[num] || {}, ed = o.editable && !x.past;
        const dCell = (x.cur ? '<b title="Ajossa nyt">▶ </b>' : x.warn ? '<b title="Ylittää ajorajan">⚠ </b>' : '') + (x.past || x.cur || !ed ? stat(x.d) : sel(num, x, 'd', roster(num), x.d, x.drvMan));
        const sCell = !ed ? stat(x.spot) : sel(num, x, 's', [...new Set([...(q.spotters || []), ...roster(num)])], x.spot, x.spotMan);
        const lapsC = ed && !x.isLast && !x.cur ? `<input class="lapin" type="number" min="1" max="${carP(num).sl * 2}" inputmode="numeric" data-num="${esc(num)}" data-n="${x.pi || x.n}" value="${Math.round(x.laps || 0)}" aria-label="Stintin ${x.n} kierrokset" title="Muuta stintin pituutta (kierrosta)">${x.save ? `<br><span class="warn" style="font-size:11px;white-space:nowrap">${Sorsa.dec(x.save, 2)} l/krs</span>` : ''}` : `${x.cur ? `${Math.round(x.laps || 0)}<small style="display:block;font-size:10px;color:var(--mute);white-space:nowrap" title="Ajossa oleva stintti: kierroksia jäljellä, ajettu">jäljellä · ajettu ${x.done}</small>` : Math.round(x.laps || 0)}${x.save ? `<br><span class="warn" style="font-size:11px;white-space:nowrap">${Sorsa.dec(x.save, 2)} l/krs</span>` : ''}`, lapsK = x.cur ? `${Math.round(x.laps || 0)} krs jäljellä (ajettu ${x.done})${x.save ? ` <span class="warn" style="font-size:11px">${Sorsa.dec(x.save, 2)} l/krs</span>` : ''}` : `${Math.round(x.laps || 0)} krs${x.save ? ` <span class="warn" style="font-size:11px;white-space:nowrap">${Sorsa.dec(x.save, 2)} l/krs</span>` : ''}`;
        const part = x.tyre && x.tmask && x.tmask !== 15 ? CORN.filter((k, i) => x.tmask & (1 << i)).join(' ') : '', rT = 'R' + (part ? `<small style="font-size:10px;margin-left:3px">${part}</small>` : '');
        const rC = x.isLast ? '<span class="mute" style="font-size:12px">maali</span>' : !ed ? (x.tyre ? `<span class="rb" style="display:inline-flex;align-items:center;justify-content:center;min-width:30px;min-height:26px" aria-pressed="true" title="Renkaanvaihto: ${part || 'kaikki'}">${rT}</span>` : '') : `<select class="rb" data-f="t" data-num="${esc(num)}" data-n="${x.pi || x.n}" data-on="${x.tyre ? 1 : 0}" aria-label="Renkaat pitissä ${x.n}" title="Renkaanvaihto pitissä: ${x.tyre ? part || 'kaikki' : 'ei renkaita'}${x.tyreMan ? ' (käsin)' : ' (taktiikka tai kuluma)'}"><option value="">${tyShort(x.tyreMan ? x.autoMask : x.tmask)}${x.tyreMan ? ' (auto)' : ''}</option>${[...new Set([0, 15, 5, 10, 3, 12, 1, 2, 4, 8, ...(x.tyreMan ? [x.tmask] : [])])].map(m => `<option value="${m}" ${x.tyreMan && m === x.tmask ? 'selected' : ''}>${tyShort(m)}</option>`).join('')}</select>`;
        return { dCell, sCell, lapsC, lapsK, rC } };
      let body = '';
      for (let i = 1; i <= maxN; i++) {
        body += `<tr${nums.every(n => { const x = plans[n].rows.find(r => r.n === i); return !x || x.past }) ? ' class="pastrow"' : ''}>` + nums.map((num, k) => { const x = plans[num].rows.find(r => r.n === i);
          if (!x) return `<td class="${k ? 'b' : ''}"></td><td></td><td></td><td></td><td></td><td></td><td></td>`;
          const cls = x.past ? 'past' : x.cur ? 'cur' : '', C = cells(num, x), lm = !x.past && S.config?.plan?.cars?.[num]?.man?.[x.pi || x.n];
          return `<td class="${k ? 'b ' : ''}${cls} ${x.drvMan ? 'man' : ''} ${x.warn ? 'warn' : ''}" ${x.warn ? `title="Ylittää ${x.warn}n"` : ''}>${C.dCell}</td><td class="${cls} ${x.spotMan ? 'man' : ''}">${C.sCell}</td><td class="n ${cls}">${x.n}</td><td class="n ${cls} ${lm ? 'man' : ''}" ${lm ? 'title="Stintin pituus muutettu käsin"' : x.save ? `title="Vaatii säästöä: enintään ${Sorsa.dec(x.save, 2)} l/krs"` : ''}>${C.lapsC}</td><td class="t ${cls}">${tm(x.tod)}</td><td class="t ${cls}">${tm(x.end)}</td><td class="${cls} ${x.tyreMan && !x.past ? 'man' : ''}">${C.rC}</td>` }).join('') + '</tr>';
      }
      /* puhelin: ajetut stintit kokoon taitettuina, ajossa oleva stintti ensimmäisenä näkyvissä */
      const card = (num, x) => { const C = cells(num, x), cls = x.past ? 'past' : x.cur ? 'cur' : '';
        return `<div class="pcard ${cls} ${x.warn ? 'warn' : ''}"><div class="pc-h"><b>${x.n}</b><span>${klo(x.tod)}–${klo(x.end).replace('klo ', '')}${irl(x.tod) ? `<small class="irl" style="display:block;font-size:11px;color:var(--mute)">irl ${irl(x.tod)}–${irl(x.end)}</small>` : ''}</span><span>${C.lapsK}</span><span class="pc-r">${C.rC}</span></div><div class="pc-d ${x.drvMan ? 'man' : ''}">${C.dCell}</div><div class="pc-s ${x.spotMan ? 'man' : ''}"><span class="mute">Spot</span>${C.sCell}</div></div>` };
      const cards = nums.map(num => { const R = plans[num].rows, P = R.filter(x => x.past), N = R.filter(x => !x.past);
        return `<div class="pcar"><h4>#${esc(num)} ${esc(S.config.cars[num].crew)}</h4>${P.length ? `<details class="pcpast"><summary>Ajetut stintit (${P.length})</summary>${P.map(x => card(num, x)).join('')}</details>` : ''}${N.map(x => card(num, x)).join('')}</div>` }).join('');
      return `<div class="uhead">${head}</div>${(k => k ? `<div class="pwide"><button type="button" class="ghost" data-pfold aria-expanded="${!o.fold}" style="min-height:32px;margin:8px 0 4px">${o.fold ? '▸ Näytä' : '▾ Piilota'} ajetut stintit (${k})</button></div>` : '')(Math.max(0, ...nums.map(n => plans[n].rows.filter(x => x.past).length)))}<div data-plan class="pwide"><div class="scroll"><table class="uni ${o.fold ? 'pfold' : ''}"><thead><tr>${nums.map((num, k) => `<th colspan="7" class="${k ? 'b' : ''}">#${esc(num)} ${esc(S.config.cars[num].crew)}</th>`).join('')}</tr><tr>${nums.map((num, k) => `<th class="${k ? 'b' : ''}">Kuski</th><th>Spot</th><th>#</th><th>Krs</th><th>Start</th><th>End</th><th>R</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div></div>
      <div data-plan class="pcards">${cards}</div>
      ${low ? `<div class="uhead ufoot">${nums.map(n => foot[n]).join('')}</div>` : ''}
      <p class="mute" style="font-size:13px;margin:8px 0 0">${o.editable ? 'Himmeät rivit on ajettu, ▶ = nyt ajossa. Keltainen reuna = muutettu käsin (kuski ja spotteri pysyvät samassa kellonajassa, vaikka pittejä tulisi lisää), ↻ = kierron mukaan automaattisesti. ' : ''}⚠ = kuski ylittäisi ajorajan. Krs-sarakkeen l/krs = stintti vaatii bensansäästöä (tavoitekulutus). Arvioitu kisan loppu: ${(e => klo(e) + (irl(e) ? ` (irl ${irl(e)})` : ''))(nums.length ? plans[nums[0]].rows.slice(-1)[0]?.end : null)}. Ajat ovat simun kellonaikoja (radan kello)${realOff() != null ? ', irl = oikea kellonaika' : '. Oikea kellonaika (irl) näkyy, kun kisa on käynnissä tai Asetuksissa on kisan alku oikeana aikana'}.</p>`;
    }

    return { fuelCall, liftOf, optGain, pitWin, runVals, drvFuel, shortStints, planMap, planDev, values, valueMsgs, valueMsgHTML, valuePaths, valueLine, measLoss, measRate, handEdits, ruleIssues, TYRE_LIMIT, tyreFc, tyName, wearK, remNowOf, pitCheck, pitReport, repair, rejoins, fuelTarget, realOff, irl, modelKey, modelOf, modelProf, carCfg, reoptPlan, CORN, R, isRace, effCls, ruleCls, roster, swapsOf, lapsByDriver, rotation, unknownDrivers, similarNames, changedAt, stintWear, fitWear, rateAt, tyreLimit, fcTemp, colorMap, otherCars, carP, scStops, raceLen, carRate, pitTime, preRace, startTod, timing, raceLapsEst, pitsDone, mandPits, spotAuto, pastStints, buildPlan, nextDriver, nextPit, rota, optLine, html, klo };
  }
  window.SorsaPlan = { make, CORN, klo };
})();
