/* Sorsa IBT: iRacingin telemetriatiedoston (.ibt) luku selaimessa paloina. Mitään ei lähetetä minnekään,
   joten myös 1 GB:n tiedosto toimii. Tulos: kierrokset, kulutus, pitit ja niistä Plannerin lähtöarvot. */
(function (root) {
  'use strict';
  const TYPES = { 0: [1, 'getUint8'], 1: [1, 'getUint8'], 2: [4, 'getInt32'], 3: [4, 'getUint32'], 4: [4, 'getFloat32'], 5: [8, 'getFloat64'] };
  const NEED = ['SessionTime', 'LapDistPct', 'FuelLevel', 'OnPitRoad', 'Speed', 'IsOnTrack', 'Lap', 'PlayerCarInPitStall', ...['LF', 'RF', 'LR', 'RR'].flatMap(c => ['L', 'M', 'R'].map(s => c + 'wear' + s))];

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
    /* rengaskuluma: iRacing päivittää lukeman varikkoruudussa (ja joskus radalta poistuttaessa). Ikä = ajettu matka kierroksina renkaanvaihdosta. */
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
            if (!W) { W = w; w.forEach((x, i) => { full[i] = x }) }
            else if (w.some((x, i) => Math.abs(x - W[i]) > 0.05)) {
              const down = w.map((x, i) => x < W[i] - 0.05);
              if (down.some(Boolean)) wear.push({ laps: WN.map((_, i) => +(dist - base[i]).toFixed(2)), used: w.map((x, i) => +(full[i] - x).toFixed(2)) });
              w.forEach((x, i) => { if (x > W[i] + 0.5) { base[i] = dist; full[i] = x } }); W = w;
            }
          }
        }
        if (!on) lapBad = true;
        if (onPit) lapPit = true;
        // lähtöviivan ylitys interpoloituna
        if (pp != null && on && prevOn && pp > 0.9 && p < 0.1 && t - pt < 1) {
          const a = (1 - pp) / (p + 1 - pp), tc = pt + a * (t - pt), fc = pf != null && f != null ? pf + a * (f - pf) : null;
          if (lastT != null) laps.push({ n: laps.length + 1, t: +(tc - lastT).toFixed(3), fuel: lastF != null && fc != null ? +(lastF - fc).toFixed(3) : null, pit: lapPit, bad: lapBad });
          lastT = tc; lastF = fc; lapPit = onPit; lapBad = false;
        }
        // pitit: pit lanen aika, paikallaanolo ja tankkaus
        if (onPit && !prevPit) pit = { tin: t, lap: laps.length + 1, still: 0, fuelT: 0, fuelAdd: 0 };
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
      const loss = pl.length && lap ? +(pl.reduce((a, l) => a + l.t, 0) - pl.length * lap - s.still).toFixed(1) : null;
      return { lap: s.lap, lane: s.lane, still: +s.still.toFixed(1), fuelAdd: +s.fuelAdd.toFixed(1), fuelT: +s.fuelT.toFixed(1),
        rate: s.fuelT > 2 ? +(s.fuelAdd / s.fuelT).toFixed(2) : null, other: s.fuelT > 0 ? +Math.max(0, s.still - s.fuelT).toFixed(1) : null, loss };
    });
    const M = meta(H.info);
    /* kuluma pisimmästä ajosta samoilla renkailla: %/kierros renkaittain */
    const wr = (wear || []).filter(x => Math.min(...x.laps) >= 0.9 && x.used.every(u => u > 0)).sort((a, b) => Math.min(...b.laps) - Math.min(...a.laps))[0];
    const wearOut = wr ? { laps: Math.min(...wr.laps), rate: wr.used.map((u, i) => +(u / wr.laps[i]).toFixed(3)) } : null;
    return { ...M, wear: wearOut, tickRate: H.tickRate, laps, stops: st, lap, fuel, nClean: lapsOk.length,
      pitLoss: md(st.map(s => s.loss).filter(x => x != null && x > 0)), rate: md(st.map(s => s.rate).filter(Boolean)),
      tyreTime: md(st.map(s => s.other).filter(x => x > 2)) };
  }

  root.SorsaIBT = { header, analyze, meta };
  if (typeof module !== 'undefined') module.exports = root.SorsaIBT;
})(typeof window !== 'undefined' ? window : globalThis);
