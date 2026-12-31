/* Spekkaus: laskenta. Lukee Bridgen kierroslokit (_laps.jsonl, Bridge 3.26+) ja laskee mallien ja autojen erot. Ei verkkoliikennettä. */
(function (g) {
  const med = a => { a = a.filter(v => v != null).sort((x, y) => x - y); const n = a.length, h = n >> 1; return !n ? null : n % 2 ? a[h] : (a[h - 1] + a[h]) / 2 };
  const uniq = a => [...new Set(a)];
  /* painotettu mediaani: [arvo, paino] */
  function wmed(P) {
    P = P.filter(p => p[0] != null && p[1] > 0).sort((a, b) => a[0] - b[0]); if (!P.length) return null; if (P.length === 1) return P[0][0];
    const W = P.reduce((a, p) => a + p[1], 0); let c = 0, pv = null, pc = 0;
    for (const [v, w] of P) { const m = (c + w / 2) / W; if (m >= .5) return pv == null ? v : pv + (v - pv) * (.5 - pc) / (m - pc); pv = v; pc = m; c += w }
    return pv
  }

  /* Loki → kierrokset. Katkennut viimeinen rivi (Bridge kirjoittaa parhaillaan) ohitetaan. */
  function parse(text) {
    let ses = null, cars = {}, ir = {}, drv = {}; const L = []; let known = false;
    for (const row of text.split('\n')) {
      if (!row.trim()) continue; let o; try { o = JSON.parse(row) } catch (e) { continue }
      if (o.ev === 'session') { if (!ses || o.sub !== ses.sub || o.sn !== ses.sn) drv = {}; ses = o; cars = {}; known = 'bounds' in o || known }
      else if (o.ev === 'car') { cars[o.num] = o; if (o.d && o.ir > 0) ir[o.d] = o.ir }
      else if (o.ev === 'drv') (drv[o.num] ||= []).push(o);   // Bridge 3.28: RacePalmiin merkitty kuski, kun kuskit ajavat samalla iRacing-tilillä
      else if (o.ev === 'lap' && ses && 'lt' in o) {
        const c = cars[o.num] || {}, dl = drv[o.num] ||= [], d = new Date((o._t - 6 * 3600) * 1000);   // ilta jatkuu aamukuuteen
        L.push({ ...o, ses, car: (c.cs || c.car || 'Tuntematon malli').trim(), cls: c.cls || '', team: c.team || '', d: o.d || c.d || '?', ir: ir[o.d] || null, dl,
          day: `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}` })
      }
    }
    for (const l of L) { const s = l.dl.filter(x => x.at <= l._t - l.lt / 2).sort((a, b) => a.at - b.at).pop(); delete l.dl; if (s && s.d !== l.d) { l.d = s.d; l.ir = null } }   // merkintä voi tulla lokiin vasta kierroksen jälkeen
    return { laps: L, ok: known, ses, cars: Object.values(cars) }
  }
  /* sama kierros kahdesta lokista (kaksi Bridgeä tai sama tiedosto kahdesti) lasketaan kerran; mittausero saa olla 0,1 s */
  function merge(lists) {
    const S = {}, out = [];
    for (const l of lists.flat()) { const a = S[[l.ses.sub || l.day, l.sn, l.num, l.n].join('|')] ||= []; if (a.some(t => Math.abs(t - l.lt) < .1)) continue; a.push(l.lt); out.push(l) }
    return out.sort((a, b) => a._t - b._t)
  }

  /* Radan jako osuuksiin: Bridgen osuusrajat, tai ilman niitä 12 yhtä pitkää osuutta 100 m ajoista. */
  function track(laps, tj) {
    const s = [...laps].reverse().find(l => l.ses.bounds)?.ses || laps[laps.length - 1].ses, tl = s.tl, C = tj?.corners || [], own = !!s.bounds;
    const B = own ? s.bounds.map(b => b / tl) : Array.from({ length: 12 }, (_, i) => Math.round(i * tl / 1200) * 100 / tl);
    const km = p => ((p % 1) * tl / 1000).toFixed(1).replace('.', ',');
    const names = B.map((b, i) => {
      const e = B[i + 1] ?? B[0] + 1, q = C.map(c => ({ n: c.n, p: c.p < B[0] ? c.p + 1 : c.p })).filter(c => c.p >= b && c.p < e).sort((x, y) => x.p - y.p);
      return q.length ? (q.length > 1 ? `T${q[0].n}–T${q[q.length - 1].n}` : `T${q[0].n}`) : `${km(b)}–${km(e)} km`
    });
    return { tl, B, names, own, C, mini: s.mini || 100, pts: tj?.pts || null, name: s.track, cfg: s.cfg }
  }
  function segs(l, T) {
    if (T.own) return l.s && l.s.length === T.B.length ? l.s : null;
    if (!l.m) return null; const k = T.B.map(b => Math.round(b * T.tl / T.mini));
    return k.map((a, i) => { let t = 0; const e = k[i + 1] ?? l.m.length; for (let q = a; q < e; q++) t += l.m[q]; return t })
  }

  /* Vertailukelpoiset: ei pittikierroksia, enintään 107 % illan ja luokan mediaanista (Hosted All Cars niputtaa kaikki luokat, joten siinä mallin mediaanista). Kaikki muut mukana (myös offtrackit). */
  function clean(laps) {
    const G = {}; for (const l of laps) if (!l.pit) (G[l.day + '|' + (/all cars/i.test(l.cls) ? l.car : l.cls) + '|' + (l.wet >= 3)] ||= []).push(l);
    return Object.values(G).flatMap(a => { const m = med(a.map(l => l.lt)); return a.filter(l => l.lt <= m * 1.07) })
  }

  /* Suora ryhmien sisällä (kiinteät ryhmävaikutukset, Huber). x voi olla lista: palautetaan ensimmäisen kulma ja keskivirhe, kun muut on otettu huomioon. */
  function slope(R) {
    const G = {}; R.forEach(r => (G[r.g] ||= []).push(r)); const A = Object.values(G).filter(a => a.length > 1).flat(), ng = uniq(A.map(r => r.g)).length, X = A.map(r => [].concat(r.x)), p = X[0]?.length;
    if (A.length - ng - p < 4) return null; let w = A.map(r => r.w || 1), b, se;
    for (let it = 0; it < 8; it++) {
      const S = {}; A.forEach((r, i) => { const s = S[r.g] ||= { w: 0, y: 0, x: Array(p).fill(0) }; s.w += w[i]; s.y += w[i] * r.y; X[i].forEach((v, j) => s.x[j] += w[i] * v) });
      const D = A.map((r, i) => X[i].map((v, j) => v - S[r.g].x[j] / S[r.g].w)), Y = A.map(r => r.y - S[r.g].y / S[r.g].w);
      const Q = Array.from({ length: p }, (_, a) => [...Array.from({ length: p }, (_, c) => D.reduce((t, d, i) => t + w[i] * d[a] * d[c], 0)), D.reduce((t, d, i) => t + w[i] * d[a] * Y[i], 0), a ? 0 : 1]), dg = Q.map((q, a) => q[a]);
      for (let a = 0; a < p; a++) { if (!(Q[a][a] > 1e-9 * dg[a])) return null; const v = Q[a][a]; Q[a] = Q[a].map(x => x / v); for (let c = 0; c < p; c++) if (c !== a) { const m = Q[c][a]; Q[c] = Q[c].map((x, k) => x - m * Q[a][k]) } }
      b = Q.map(q => q[p]); const e = Y.map((y, i) => y - D[i].reduce((t, d, j) => t + d * b[j], 0)), sc = 1.4826 * med(e.map(Math.abs)) || 1e-6;
      se = Math.sqrt(e.reduce((a, v, i) => a + w[i] * v * v, 0) / (A.length - ng - p) * Q[0][p + 1]);
      w = e.map((v, i) => (A[i].w || 1) * Math.min(1, 1.5 * sc / Math.abs(v || 1e-9)))
    }
    return { b: b[0], se, n: A.length }
  }

  /* Vakiointi: radan lämpö (saman kuskin kierroksista) ja iRating (saman mallin kuskeista). Käytetään vain, kun yhteys näkyy datasta selvästi ja on uskottava.
     Rata viilenee samalla, kun kuskit oppivat: kuskin kierrosmäärä on mukana sovituksessa, ja lämpö vakioidaan vain, jos se erottuu oppimisesta. */
  function fit(laps) {
    const T0 = med(laps.map(l => l.tt)), F = { T0, relT: 0, relI: 0, ir0: null }, who = l => l.d + '|' + l.car;
    const tt = laps.map(l => l.tt).filter(v => v != null);
    if (tt.length && Math.max(...tt) - Math.min(...tt) >= 2) {
      const k = {}, s = slope([...laps].sort((a, b) => a._t - b._t).filter(l => l.tt != null).map(l => { const q = k[who(l)] = (k[who(l)] || 0) + 1; return { g: who(l), x: [l.tt - T0, q, Math.log(q)], y: Math.log(l.lt) } }));
      if (s && s.b > 3 * s.se && s.b < .002) F.relT = s.b
    }
    const G = {}; laps.forEach(l => { if (l.ir) (G[who(l)] ||= []).push(l) });
    const D = Object.values(G).filter(a => a.length >= 3).map(a => ({ g: a[0].car, x: Math.log(a[0].ir), y: med(a.map(l => Math.log(l.lt) - F.relT * ((l.tt ?? T0) - T0))), w: Math.min(a.length, 10), ir: a[0].ir }));
    F.ir0 = med(D.map(d => d.ir));
    if (D.length >= 8) { const s = slope(D); if (s && s.b < -2 * s.se && s.b > -.1) F.relI = s.b }
    return F
  }
  const factor = (l, F) => F ? 1 - F.relT * ((l.tt ?? F.T0) - F.T0) - (l.ir && F.ir0 ? F.relI * Math.log(l.ir / F.ir0) : 0) : 1;

  /* Havainnot: kunkin kuskin tyypillinen (mediaani) kierros, osuudet, mutkat; each = jokainen kierros omana havaintonaan (yksittäisen auton vertailu).
     Huippunopeus ilman imua, jos sellaisia kierroksia on vähintään 3. Alle 3 kierroksen kuskit jätetään pois vain, jos muita on vähintään 3. */
  function drivers(laps, T, F, minis, each) {
    const G = {}; laps.forEach((l, i) => (G[each ? i : l.d + '|' + l.car] ||= []).push(l));
    let D = Object.values(G); const big = D.filter(a => a.length >= 3), skip = each && laps.filter(l => l.vx && !l.tow).length >= 3; if (big.length >= 3) D = big;
    return D.map(a => {
      const f = a.map(l => factor(l, F)), S = a.map(l => segs(l, T)), top = a.filter(l => l.vx), free = top.filter(l => !l.tow), v = l => Math.max(...l.vx.filter(x => x != null));
      const vc = T.C.map(c => med(a.map((l, i) => l.vc?.['t' + c.n] != null ? l.vc['t' + c.n] / f[i] : null)));
      const o = { n: a.length, d: a[0].d, car: a[0].car, ir: a[0].ir, w: Math.min(a.length, 15), lt: med(a.map((l, i) => l.lt * f[i])),
        vmax: skip && a[0].tow ? null : top.length ? med((free.length >= 3 ? free : top).map(v)) : med(a.map(l => l.m ? T.mini * 3.6 / Math.min(...l.m.slice(0, -1)) : null)), tow: !skip && free.length < 3 && top.some(l => l.tow), vc, s: T.B.map((_, k) => med(S.map((s, i) => s ? s[k] * f[i] : null))) };
      if (minis) { const M = a.map((l, i) => l.m ? [l.m, f[i]] : null).filter(Boolean), K = M.length ? M[0][0].length : 0; o.m = Array.from({ length: K }, (_, k) => med(M.map(([m, q]) => m[k] * q))) }
      return o
    })
  }
  const TY = ['nopea', 'keski', 'hidas'];
  /* yhden joukon tunnusluvut kuskeista */
  function point(D, T) {
    const q = f => wmed(D.map(d => [f(d), d.w])), vc = T.C.map((_, i) => q(d => d.vc[i])), r = { lt: q(d => d.lt), vmax: q(d => d.vmax), s: T.B.map((_, i) => q(d => d.s[i])), vc };
    for (const t of TY) { const a = T.C.map((c, i) => c.t === t ? vc[i] : null).filter(v => v != null), n = T.C.filter(c => c.t === t).length; r[t] = n && a.length === n ? a.reduce((x, y) => x + y, 0) / n : null }
    return r
  }
  /* toistettava satunnaisluku, jotta sama data antaa aina saman tuloksen */
  const rnd = s => () => { s |= 0; s = s + 0x6D2B79F5 | 0; let t = Math.imul(s ^ s >>> 15, 1 | s); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296 };
  const flat = p => [p.lt, p.vmax, ...TY.map(t => p[t]), ...p.s, ...p.vc];
  /* Studentin t-jakauman kvantiili: x = √v·tan θ, tiheys ∝ cos^(v−1) θ */
  const tm = {}; function tq(p, v) {
    v = Math.max(1, Math.round(v * 2) / 2); const key = p.toFixed(6) + '|' + v; if (tm[key]) return tm[key]; const n = 4000, h = Math.PI / 2 / n, c = [0]; for (let i = 0; i < n; i++) c.push(c[i] + Math.cos((i + .5) * h) ** (v - 1));
    const g = (2 * p - 1) * c[n]; let i = 0; while (c[i + 1] < g) i++; return tm[key] = Math.sqrt(v) * Math.tan((i + (g - c[i]) / (c[i + 1] - c[i])) * h)
  }
  /* havaintojen hajonnasta mediaanin keskivirheen neliö ja vapausasteet; 1,25 = mediaanin epävarmuus keskiarvoon verrattuna */
  function spread(P) {
    P = P.filter(p => p[0] != null); const W = P.reduce((a, p) => a + p[1], 0), n = W * W / P.reduce((a, p) => a + p[1] * p[1], 0); if (P.length < 3) return null;
    const m = P.reduce((a, p) => a + p[0] * p[1], 0) / W, v = P.reduce((a, p) => a + p[1] * (p[0] - m) ** 2, 0) / W / (1 - 1 / n); return { q: 1.5625 * v / n, df: n - 1 }
  }
  const cols = (D, T) => { const n = T.C.length; return flat({ lt: d => d.lt, vmax: d => d.vmax, ...Object.fromEntries(TY.map(t => { const I = T.C.map((c, i) => c.t === t ? i : -1).filter(i => i >= 0); return [t, d => { const a = I.map(i => d.vc[i]).filter(v => v != null); return n && I.length && a.length === I.length ? a.reduce((x, y) => x + y, 0) / a.length : null }] })), s: T.B.map((_, i) => d => d.s[i]), vc: T.C.map((_, i) => d => d.vc[i]) }).map(f => D.map(d => [f(d), d.w])) };
  /* yhden joukon epävarmuus (±, 90 %) kierrosajalle */
  const margin = D => { const s = spread(D.map(d => [d.lt, d.w])); return s ? tq(.95, s.df) * Math.sqrt(s.q) : null };
  /* Ero a − b ja sen epävarmuus (Welchin t, 90 %) havaintojen hajonnasta. Koska vertailuja on monta, raja on tiukempi: tunnusluvut yhdessä, osuudet yhdessä ja mutkat
     yhdessä näyttävät satunnaisen eron varmana noin kerran kymmenestä. Alle 3 havaintoa: erosta ei voi sanoa mitään varmaa. */
  function compare(DA, DB, T) {
    const A = point(DA, T), B = point(DB, T), a = flat(A), b = flat(B), few = DA.length < 3 || DB.length < 3, ca = cols(DA, T), cb = cols(DB, T), n = T.B.length;
    const d = a.map((v, i) => {
      if (v == null || b[i] == null) return null; const x = spread(ca[i]), y = spread(cb[i]), d = v - b[i]; if (few || !x || !y) return { d, e: null, sure: false };
      const k = i === 0 ? 1 : i < 5 ? 4 : i < 5 + n ? n : T.C.length, q = x.q + y.q, df = q ? q * q / (x.q * x.q / x.df + y.q * y.q / y.df) : 1, e = tq(1 - .05 / k, df) * Math.sqrt(q); return { d, e, sure: Math.abs(d) > e }
    });
    return { A, B, few, lt: d[0], vmax: d[1], nopea: d[2], keski: d[3], hidas: d[4], s: d.slice(5, 5 + n), vc: d.slice(5 + n) }
  }
  /* nopeus 100 m pätkittäin (km/h) */
  function profile(D, T) {
    const M = D.filter(d => d.m && d.m.length); if (!M.length) return null; const K = M[0].m.length, last = T.tl - (K - 1) * T.mini;
    return Array.from({ length: K }, (_, k) => { const t = wmed(M.filter(d => d.m.length === K).map(d => [d.m[k], d.w])); return t ? (k === K - 1 ? last : T.mini) / t * 3.6 : null })
  }
  /* Stintit: saman auton peräkkäiset täydet kierrokset ilman pittiä, sama kuski. Pitti, hinaus ja Active Reset katkaisevat ajon (kierros jää kesken, numero puuttuu). Pudotus vasta 4 kierroksesta. */
  function stints(laps, ok) {
    const G = {}; laps.forEach(l => (G[[l.ses.sub || l.day, l.sn, l.num, l.team].join('|')] ||= []).push(l)); const out = [];
    for (const a of Object.values(G)) { a.sort((x, y) => x.n - y.n); let c = null; for (const l of a) { if (l.pit) { c = null; continue } if (!c || l.d !== c[c.length - 1].d || l.n !== c[c.length - 1].n + 1) out.push(c = []); c.push(l) } }
    return out.map(a => { const l = a.filter(x => ok.has(x)); return { l, d: a[0].d, num: a[0].num, team: a[0].team, car: a[0].car, day: a[0].day } }).filter(s => s.l.length >= 2)
      .map(s => { const l = s.l, K = []; if (l.length < 4) return { ...s, n: l.length, pace: med(l.map(x => x.lt)), drop: null, dropE: null }; for (let i = 0; i < l.length; i++) for (let j = i + 1; j < l.length; j++) K.push((l[j].lt - l[i].lt) / (l[j].n - l[i].n)); const len = l[l.length - 1].n - l[0].n, b = med(K), c = med(l.map(x => x.lt - b * x.n)), mx = l.reduce((a, x) => a + x.n, 0) / l.length, sd = 1.4826 * med(l.map(x => Math.abs(x.lt - b * x.n - c))) * Math.sqrt(l.length / (l.length - 2)); return { ...s, n: l.length, pace: med(l.map(x => x.lt)), drop: b * len, dropE: tq(.95, l.length - 2) * sd / Math.sqrt(l.reduce((a, x) => a + (x.n - mx) ** 2, 0)) * len } })
  }

  /* Luokkalista: rivit "Kuski; luokka; tiimi" tai RacePalmin osallistujalista sellaisenaan (luokan otsikko, numero, tiimi, kuskit pisteillä erotettuina) */
  const KL = ['Pro', 'Pro-Am', 'Rataketut', 'Aloittelijat'], kl = s => { const x = s.trim().toLowerCase(); return KL.find(k => k.toLowerCase() === x || x === { Rataketut: 'ratakettu', Aloittelijat: 'aloittelija' }[k]) };
  const toks = s => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/ø/g, 'o').replace(/æ/g, 'ae').replace(/[^a-z\s-]/g, '').split(/[\s-]+/).filter(Boolean);
  function roster(text) {
    const R = []; let k = null, nr = '', team = ''; const add = (n, k, t) => { n = n.trim(); if (n && toks(n).length) R.push({ n, k, t: (t || '').trim() }) };
    for (const x of text.split(/\r?\n/).map(s => s.trim())) {
      if (!x || /^(muokkaa|edit)\b/i.test(x)) continue;
      if (/[;\t]/.test(x)) { const [n, c, ...t] = x.split(/[;\t]/); if (kl(c || '')) add(n, kl(c), t.join(' ')); continue }
      if (kl(x)) { k = kl(x); nr = team = ''; continue } if (/^\d+\s+(tiimiä|teams?)\b/i.test(x)) continue;
      if (/^#?\d{1,3}$/.test(x)) { nr = x.replace('#', ''); team = ''; continue }
      if (k && nr && !team) { team = x.replace(/\s*muokkaa.*$/i, ''); continue }
      if (k && nr) for (const n of x.split('·')) add(n, k, `#${nr} ${team}`)
    }
    return R
  }
  /* iRacing-nimi → listan rivi: täsmälleen sama nimi (ääkköset, numerot ja kirjainkoko ohitetaan) tai sama etu- ja sukunimi, jos osumia on vain yksi */
  function lookup(R) {
    const T = R.map(r => ({ r, t: toks(r.n) })), M = {};
    return d => { if (d in M) return M[d]; const q = toks(d || ''), s = q.join(' '), one = a => { const k = uniq(a.map(x => x.r.k + x.r.t)); return k.length === 1 ? a[0].r : null };
      const a = T.filter(x => x.t.join(' ') === s), b = T.filter(x => x.t.length > 1 && q.length > 1 && x.t[0] === q[0] && x.t[x.t.length - 1] === q[q.length - 1]); return M[d] = a.length ? one(a) : one(b) }
  }

  /* Kilpailijat autoittain ajettuina aikoina: tyypillinen, paras, keskiarvo, hajonta (keskimmäisen puolikkaan leveys) ja yli 107 % kierrosten määrä */
  function rivals(raw, ok) {
    const G = {}; for (const l of raw) if (!l.pit) (G[l.num + '|' + l.team] ||= []).push(l);
    const q = (a, p) => { const x = (a.length - 1) * p, i = Math.floor(x); return a[i] + ((a[i + 1] ?? a[i]) - a[i]) * (x - i) };
    return Object.entries(G).map(([k, all]) => { const l = all.filter(x => ok.has(x)), t = l.map(x => x.lt).sort((a, b) => a - b), z = all[all.length - 1]; return { k, num: z.num, team: z.team, car: z.car, n: t.length, slow: all.length - t.length, typ: med(t), best: t[0] ?? null, avg: t.length ? t.reduce((a, b) => a + b, 0) / t.length : null, iqr: t.length >= 4 ? q(t, .75) - q(t, .25) : null, d: uniq(all.map(x => x.d)) } }).sort((a, b) => (a.typ ?? 1e9) - (b.typ ?? 1e9))
  }

  /* Esimerkkidata: keksityt mallit ja kuskit oikealla radalla, samassa muodossa kuin Bridgen loki */
  function demo(tj, bounds) {
    const R = rnd(11), N = () => Math.sqrt(-2 * Math.log(R() + 1e-9)) * Math.cos(6.2832 * R()), tl = tj.len, K = Math.ceil(tl / 100), C = tj.corners;
    const M = [['Aston Martin', 271.5, 1.006, 1, .997], ['BMW', 275.8, .994, .998, 1.004], ['Mercedes', 273, 1, 1.003, .995], ['Ferrari', 274.1, 1.004, .996, .99], ['McLaren', 270.2, 1.01, 1, .986], ['Audi', 272.2, .997, .992, 1], ['Ford', 276.4, .99, .988, 1.001]], cnt = [5, 8, 5, 4, 4, 2, 2];
    const prof = M.map(m => Array.from({ length: K }, (_, k) => { const x = k * 100 + 50; let v = m[1] / 3.6; for (const c of C) { const w = c.v / 3.6 * m[2 + TY.indexOf(c.t)], z = c.p * tl; let q = x - z; if (q > tl / 2) q -= tl; if (q < -tl / 2) q += tl; v = Math.min(v, Math.sqrt(w * w + (q < 0 ? -q * 24 : q * 7.5))) } return Math.min(100, tl - k * 100) / v }));
    const files = [], cars = []; let num = 10; cnt.forEach((n, i) => { for (let k = 0; k < n; k++) cars.push({ i, num: String(num += 3), team: `Tiimi ${String.fromCharCode(65 + cars.length % 26)}${cars.length > 25 ? 2 : ''}`, ds: [0, 1].map(q => ({ d: `Kuski ${cars.length * 2 + q + 1}`, ir: Math.round(2000 + R() * 4500), z: N() * .003 })) }) });
    [[1798480800, 34], [1798567200, 27]].forEach(([t0, temp], e) => {
      const o = [{ ev: 'session', _t: t0, v: 'esimerkki', sub: 900 + e, sid: 1, sn: 0, type: 'Practice', name: 'PRACTICE', tid: tj.tid, track: tj.name, cfg: '', tl, bounds, mini: 100 }], ev = [];
      for (const c of cars) { if (c.i === 5 && !e) continue; let t = t0 + R() * 1500, n = 0; c.ds.forEach((d, q) => {
        ev.push({ ev: 'car', _t: t, num: c.num, car: M[c.i][0], cs: M[c.i][0], cls: 'GT3', team: c.team, d: d.d, ir: d.ir }); const L = 4 + Math.floor(R() * 4);
        for (let k = 1; k <= L; k++) { const tt = temp - (t - t0) / 3600 * 2, dt = 1 + d.z - .055 * Math.log(d.ir / 3500) + .0006 * (tt - 30) + .0004 * k + Math.abs(N()) * .0025 + (R() < .06 ? .02 : 0) + (k === 1 ? .08 : 0), m = prof[c.i].map(x => x * dt * (1 + N() * .008)), cum = [0]; m.forEach(x => cum.push(cum[cum.length - 1] + x));
          const at = b => { const f = Math.floor(b / 100); return cum[f] + m[f] * (b % 100) / 100 }, lt = cum[K], b = bounds.map(at), s = b.map((x, j) => j < b.length - 1 ? b[j + 1] - x : lt - x + b[0]), tow = R() < .3 ? 1 : 0, vm = M[c.i][1] + (tow ? 5 : 0) + N(); t += lt;
          ev.push({ ev: 'lap', _t: Math.round(t), sn: 0, num: c.num, te: Math.round(t - t0), lt: +lt.toFixed(3), s: s.map(x => +x.toFixed(3)), pit: k === 1, tr: 0, d: d.d, ...(k > 1 ? { vx: bounds.map((_, j) => +(j === 9 ? vm : vm - 20).toFixed(1)), vc: Object.fromEntries(C.map(x => ['t' + x.n, +(x.v * M[c.i][2 + TY.indexOf(x.t)] / dt * (1 + N() * .012)).toFixed(1)])), m: m.map(x => +x.toFixed(3)), ...(tow ? { tow: 1 } : {}) } : {}), n: ++n, sl: k, tt: +tt.toFixed(1), air: 20, wet: 1, fl: 0 }) }
        t += 200 }) }
      files.push({ name: `esimerkki_ilta${e + 1}_laps.jsonl`, text: [...o, ...ev.sort((a, b) => a._t - b._t)].map(x => JSON.stringify(x)).join('\n') })
    });
    return files
  }
  g.Spek = { med, wmed, uniq, parse, merge, track, segs, clean, slope, fit, factor, drivers, point, compare, margin, tq, profile, stints, rivals, roster, lookup, KL, demo, TY }
})(typeof window !== 'undefined' ? window : globalThis);
