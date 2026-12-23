/* Sorsa IBT: iRacingin telemetriatiedoston (.ibt) luku selaimessa paloina. Mitään ei lähetetä minnekään,
   joten myös 1 GB:n tiedosto toimii. Tulos: kierrokset, kulutus, pitit ja niistä Plannerin lähtöarvot. */
(function (root) {
  'use strict';
  const TYPES = { 0: [1, 'getUint8'], 1: [1, 'getUint8'], 2: [4, 'getInt32'], 3: [4, 'getUint32'], 4: [4, 'getFloat32'], 5: [8, 'getFloat64'] };
  const CAUTION = 0x4000 | 0x8000;   // turva-auto
  const NEED = ['SessionTime', 'LapDistPct', 'FuelLevel', 'OnPitRoad', 'Speed', 'IsOnTrack', 'Lap', 'PlayerCarInPitStall', 'PitSvFlags', 'PitstopActive', 'SessionFlags', ...['LF', 'RF', 'LR', 'RR'].flatMap(c => ['L', 'M', 'R'].map(s => c + 'wear' + s))];

  /* src: File/Blob tai {size, slice(a,b) -> Promise<ArrayBuffer>} */
  const read = (src, a, b) => src.arrayBuffer ? src.slice(a, b).arrayBuffer() : src.slice(a, b);

  async function header(src) {
    const h = new DataView(await read(src, 0, 144));
    const H = { tickRate: h.getInt32(8, true), infoLen: h.getInt32(16, true), infoOff: h.getInt32(20, true), numVars: h.getInt32(24, true),
      varOff: h.getInt32(28, true), bufLen: h.getInt32(36, true), bufOff: h.getInt32(52, true), records: h.getInt32(140, true) };
    const vb = new DataView(await read(src, H.varOff, H.varOff + H.numVars * 144)), dec = new TextDecoder('latin1');
    H.vars = {};
    for (let i = 0; i < H.numVars; i++) {
      const o = i * 144, name = dec.decode(new Uint8Array(vb.buffer, o + 16, 32)).replace(/\0.*$/s, '');
      H.vars[name] = { type: vb.getInt32(o, true), off: vb.getInt32(o + 4, true), count: vb.getInt32(o + 8, true) };
    }
    H.info = new TextDecoder('windows-1252').decode(await read(src, H.infoOff, H.infoOff + H.infoLen)).replace(/\0+$/, '');
    if (!(H.records > 0)) H.records = Math.floor((src.size - H.bufOff) / H.bufLen);
    return H;
  }

  /* Yksinkertainen YAML-haku: ensimmäinen avain annetun lohkon sisällä. */
  function yval(info, key, block) {
    let s = info;
    if (block) { const i = s.indexOf(block + ':'); if (i < 0) return null; s = s.slice(i) }
    const m = s.match(new RegExp('^\\s*' + key + ':\\s*(.*)$', 'm'));
    return m ? m[1].trim().replace(/^"|"$/g, '') : null;
  }
  function meta(info) {
    const idx = yval(info, 'DriverCarIdx', 'DriverInfo');
    let car = null;
    if (idx != null) { const re = new RegExp('-\\s*CarIdx:\\s*' + idx + '\\s*\\n([\\s\\S]*?)(?:\\n\\s*-\\s*CarIdx:|$)'); const di = info.slice(Math.max(0, info.indexOf('DriverInfo:'))), m = di.match(re); if (m) car = yval(m[1], 'CarScreenName') }
    const num = s => { const v = parseFloat(String(s || '').replace(/[^0-9.\-]/g, '')); return isFinite(v) ? v : null };
    const maxL = num(yval(info, 'DriverCarFuelMaxLtr', 'DriverInfo')), pct = num(yval(info, 'DriverCarMaxFuelPct', 'DriverInfo'));
    return { track: yval(info, 'TrackDisplayName', 'WeekendInfo'), trackId: num(yval(info, 'TrackID', 'WeekendInfo')), car,
      tank: maxL ? Math.round(maxL * (pct || 1) * 10) / 10 : null };
  }

  async function analyze(src, onProgress) {
    const H = await header(src), V = {};
    NEED.forEach(n => { if (H.vars[n]) V[n] = H.vars[n] });
    if (!V.SessionTime || !V.LapDistPct) throw new Error('Tiedostosta puuttuu ajoitusdata (SessionTime/LapDistPct).');
    const get = (dv, o, n) => { const v = V[n]; if (!v) return null; const [, fn] = TYPES[v.type]; return dv[fn](o + v.off, true) };
    const laps = [], stops = [];
    let pt = null, pp = null, pf = null, lastT = null, lastF = null, lapPit = false, lapBad = false, pit = null, prevPit = false, prevOn = true;
    /* rengaskuluma: iRacing päivittää lukeman ruutuun tultaessa ja radalta poistuttaessa, EI renkaanvaihdossa. Vaihto näkyy siitä, että renkaan PitSvFlags-bitti
       sammuu huollon aikana. full = pinta ja base = ajettu matka, kun nykyinen rengas laitettiin alle; rd = matka edellisellä lukemalla. */
    const team = /[1-9]/.test(yval(H.info, 'TeamRacing', 'WeekendInfo') || '0'), hasB = !!(V.PitSvFlags && V.PitstopActive); let rd = 0, bits = null, act = false, lapCau = false, wasOff = false;
    const WN = ['LF', 'RF', 'LR', 'RR'], hasW = WN.every(c => V[c + 'wearL'] && V[c + 'wearM'] && V[c + 'wearR']); let dist = 0, W = null, rec = 0; const base = [0, 0, 0, 0], full = [100, 100, 100, 100], wear = [];
    const CH = Math.max(1, Math.floor((16 << 20) / H.bufLen));
    for (let r0 = 0; r0 < H.records; r0 += CH) {
      const n = Math.min(CH, H.records - r0), buf = await read(src, H.bufOff + r0 * H.bufLen, H.bufOff + (r0 + n) * H.bufLen), dv = new DataView(buf);
      const m = Math.floor(buf.byteLength / H.bufLen);
      for (let k = 0; k < m; k++) {
        const o = k * H.bufLen, t = get(dv, o, 'SessionTime'), p = get(dv, o, 'LapDistPct'), f = get(dv, o, 'FuelLevel'),
          onPit = !!get(dv, o, 'OnPitRoad'), on = V.IsOnTrack ? !!get(dv, o, 'IsOnTrack') : true, v = get(dv, o, 'Speed') || 0;
        if (pp != null && p != null) { let dp = p - pp; if (dp < -0.5) dp += 1; if (dp > 0 && dp < 0.05) dist += dp }
        if (hasW && rec++ % 15 === 0) {
          const w = WN.map(c => { const a = ['L', 'M', 'R'].map(s => get(dv, o, c + 'wear' + s)); return (a[0] + a[1] + a[2]) / 3 * (Math.max(...a) <= 1.001 ? 100 : 1) });
          if (w.every(x => x > 0)) {
            if (!W) { W = w; if (team || !get(dv, o, 'PlayerCarInPitStall')) w.forEach((x, i) => { full[i] = x }) }   // oma testiajo alkaa tallista uusilla renkailla
            else if (w.some((x, i) => Math.abs(x - W[i]) > 0.05)) {
              w.forEach((x, i) => { if (x > full[i] + 0.5) { full[i] = 100; base[i] = rd } });   // vaihto jäi näkemättä edellisessä pysähdyksessä
              wear.push({ laps: WN.map((_, i) => +(dist - base[i]).toFixed(2)), used: w.map((x, i) => +(full[i] - x).toFixed(2)) }); W = w; rd = dist;
            }
          }
        }
        if (hasB) { const b = (get(dv, o, 'PitSvFlags') || 0) & 15, a = !!get(dv, o, 'PitstopActive'); if (bits != null && (a || act)) { const off = bits & ~b; if (off) { for (let i = 0; i < 4; i++) if (off & (1 << i)) { full[i] = 100; base[i] = dist } if (pit) pit.ch |= off } } bits = b; act = a }
        if (!on) wasOff = true; else if (wasOff) { wasOff = false; if (!team && get(dv, o, 'PlayerCarInPitStall')) for (let i = 0; i < 4; i++) { full[i] = 100; base[i] = dist } }   // tallista uusilla renkailla
        if (((get(dv, o, 'SessionFlags') || 0) & CAUTION) !== 0) lapCau = true;
        if (!on) lapBad = true;
        if (onPit) lapPit = true;
        // lähtöviivan ylitys interpoloituna
        if (pp != null && on && prevOn && pp > 0.9 && p < 0.1 && t - pt < 1) {
          const a = (1 - pp) / (p + 1 - pp), tc = pt + a * (t - pt), fc = pf != null && f != null ? pf + a * (f - pf) : null;
          if (lastT != null) laps.push({ n: laps.length + 1, t: +(tc - lastT).toFixed(3), fuel: lastF != null && fc != null ? +(lastF - fc).toFixed(3) : null, pit: lapPit, bad: lapBad, cau: lapCau });
          lastT = tc; lastF = fc; lapPit = onPit; lapBad = false; lapCau = false;
        }
        // pitit: pit lanen aika, paikallaanolo ja tankkaus
        if (onPit && !prevPit) pit = { tin: t, lap: laps.length + 1, still: 0, fuelT: 0, fuelAdd: 0, ch: 0 };
        if (pit && onPit && pt != null) {
          const dt = t - pt;
          if (dt > 0 && dt < 1) {
            if (v < 0.3) pit.still += dt;
            if (pf != null && f != null && f - pf > 1e-4) { pit.fuelT += dt; pit.fuelAdd += f - pf }
          }
        }
        if (pit && !onPit && prevPit) { pit.tout = t; pit.lane = +(t - pit.tin).toFixed(2); stops.push(pit); pit = null }
        pt = t; pp = p; pf = f; prevPit = onPit; prevOn = on;
      }
      onProgress && onProgress(Math.min(1, (r0 + n) / H.records));
    }
    return summarize(H, laps, stops, wear);
  }

  function summarize(H, laps, stops, wear) {
    const md = a => { const s = a.slice().sort((x, y) => x - y), n = s.length; return n ? (n % 2 ? s[(n - 1) / 2] : (s[n / 2 - 1] + s[n / 2]) / 2) : null };
    // kaikki kierrokset (myös offtrack) paitsi pittien sisään-/ulostulot, ensimmäinen kierros ja yli 107 % mediaanista (tow, reset, turva-auto)
    const long = (md(laps.map(l => l.t)) || 0) > 300, clean = laps.filter(l => !l.pit && !l.bad && (l.n > 1 || long) && l.t > 20);   // pitkällä radalla yksikin täysi kierros riittää
    const base = md(clean.map(l => l.t)), lapsOk = clean.filter(l => l.t <= base * 1.07);
    const lap = md(lapsOk.map(l => l.t)), fuel = md(lapsOk.map(l => l.fuel).filter(x => x > 0));
    const st = stops.filter(s => s.lane > 5).map(s => {
      const pl = laps.filter(l => l.pit && l.n >= s.lap - 1 && l.n <= s.lap + 1);
      const loss = pl.length && lap && !pl.some(l => l.cau) ? +(pl.reduce((a, l) => a + l.t, 0) - pl.length * lap - s.still).toFixed(1) : null;
      const nch = [1, 2, 4, 8].filter(b => s.ch & b).length, ot = Math.max(0, s.still - s.fuelT);
      return { lap: s.lap, nch, each: nch && ot > 2 ? +(ot / nch).toFixed(1) : null, lane: s.lane, still: +s.still.toFixed(1), fuelAdd: +s.fuelAdd.toFixed(1), fuelT: +s.fuelT.toFixed(1),
        rate: s.fuelT > 2 ? +(s.fuelAdd / s.fuelT).toFixed(2) : null, other: s.fuelT > 0 ? +Math.max(0, s.still - s.fuelT).toFixed(1) : null, loss };
    });
    const M = meta(H.info);
    /* kuluma pisimmästä ajosta samoilla renkailla: %/kierros renkaittain */
    const wr = (wear || []).filter(x => Math.min(...x.laps) >= 0.9 && x.used.every(u => u > 0)).sort((a, b) => Math.min(...b.laps) - Math.min(...a.laps))[0];
    const wearOut = wr ? { laps: Math.min(...wr.laps), rate: wr.used.map((u, i) => +(u / wr.laps[i]).toFixed(3)) } : null;
    return { ...M, wear: wearOut, tickRate: H.tickRate, laps, stops: st, lap, fuel, nClean: lapsOk.length,
      pitLoss: md(st.map(s => s.loss).filter(x => x != null && x > 0)), rate: md(st.map(s => s.rate).filter(Boolean)),
      tyreEach: md(st.map(s => s.each).filter(Boolean)), tyreTime: md(st.map(s => s.other).filter(x => x > 2)) };
  }

  /* 3.37: kokonaiset kierrokset 10 m välein (samat kentät kuin Bridgen lähettämä telemetria): {dm, t, v, th, br, lt, fuel, n}. Pitti- ja keskeytyneet kierrokset pois. */
  async function traces(src, onProgress) {
    const H = await header(src), M = meta(H.info), need = ['SessionTime', 'LapDistPct', 'Speed', 'Throttle', 'Brake', 'FuelLevel', 'OnPitRoad', 'IsOnTrack'];
    for (const n of need.slice(0, 5)) if (!H.vars[n]) throw new Error('Tiedostosta puuttuu ' + n + '.');
    const km = parseFloat(yval(H.info, 'TrackLength', 'WeekendInfo')) || 0, len = km * 1000; if (!(len > 500)) throw new Error('Radan pituus puuttuu tiedostosta.');
    const N = Math.floor(len / 10) + 1, get = (dv, o, n) => { const v = H.vars[n]; return v ? dv[TYPES[v.type][1]](o + v.off, true) : null }, out = [];
    let cur = null, pp = null, pt = null, n = 0; const CH = Math.max(1, Math.floor((16 << 20) / H.bufLen));
    const close = (tc, f1) => { if (!cur || cur.bad || cur.s.length < 200) return; const S = cur.s, L = { dm: 10, t: [], v: [], th: [], br: [], n: cur.n, lt: +(tc - cur.t0).toFixed(3), fuel: cur.f0 != null && f1 != null ? +(cur.f0 - f1).toFixed(3) : null }; let j = 0;
      for (let i = 0; i < N; i++) { const p = i * 10 / len; while (j < S.length - 2 && S[j + 1][0] < p) j++; const a = S[j], b = S[j + 1], w = b[0] > a[0] ? Math.min(1, Math.max(0, (p - a[0]) / (b[0] - a[0]))) : 0; L.t.push(a[1] + w * (b[1] - a[1]) - cur.t0); L.v.push((a[2] + w * (b[2] - a[2])) * 3.6); L.th.push((a[3] + w * (b[3] - a[3])) * 100); L.br.push((a[4] + w * (b[4] - a[4])) * 100) }
      out.push(L) };
    for (let r0 = 0; r0 < H.records; r0 += CH) {
      const c = Math.min(CH, H.records - r0), buf = await read(src, H.bufOff + r0 * H.bufLen, H.bufOff + (r0 + c) * H.bufLen), dv = new DataView(buf), m = Math.floor(buf.byteLength / H.bufLen);
      for (let k = 0; k < m; k++) {
        const o = k * H.bufLen, t = get(dv, o, 'SessionTime'), p = get(dv, o, 'LapDistPct'), f = get(dv, o, 'FuelLevel'), on = H.vars.IsOnTrack ? !!get(dv, o, 'IsOnTrack') : true;
        if (pp != null && pp > 0.9 && p < 0.1) { if (t - pt < 1) { const w = (1 - pp) / (p + 1 - pp), tc = pt + w * (t - pt); close(tc, f); cur = { t0: tc, f0: f, s: [], n: ++n, bad: false } } else cur = null }
        if (cur) { if (!on || get(dv, o, 'OnPitRoad') || pp != null && p < pp - 0.001 && pp < 0.9) cur.bad = true; const L = cur.s[cur.s.length - 1]; if (!L || p > L[0]) cur.s.push([p, t, get(dv, o, 'Speed'), get(dv, o, 'Throttle'), get(dv, o, 'Brake')]) }
        pt = t; pp = p;
      }
      onProgress && onProgress(Math.min(1, (r0 + c) / H.records));
    }
    return { ...M, len, laps: out };
  }

  root.SorsaIBT = { header, analyze, meta, traces };
  if (typeof module !== 'undefined') module.exports = root.SorsaIBT;
})(typeof window !== 'undefined' ? window : globalThis);
