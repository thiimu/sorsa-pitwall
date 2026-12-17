// iRacing .ibt parser: reads only the channels needed for lap / fuel analysis.
// readRange(start, length) -> Promise<ArrayBuffer>
async function parseIbt(readRange, fileSize, fileName, onProgress) {
  const hb = new DataView(await readRange(0, 144));
  const tickRate = hb.getInt32(8, true) || 60;
  const siLen = hb.getInt32(16, true), siOff = hb.getInt32(20, true);
  const numVars = hb.getInt32(24, true), vhOff = hb.getInt32(28, true);
  const bufLen = hb.getInt32(36, true);
  const bufOff = hb.getInt32(52, true);
  let startDate = null;
  try { const s = Number(hb.getBigInt64(112, true)); if (s > 1e9 && s < 4e9) startDate = s * 1000; } catch (e) {}
  const recCountHdr = hb.getInt32(140, true);
  if (!(bufLen > 0) || !(numVars > 0) || !(bufOff > 0)) throw new Error('Ei näytä .ibt-tiedostolta');

  const vb = new DataView(await readRange(vhOff, numVars * 144));
  const str = (dv, o, n) => { let s = ''; for (let i = 0; i < n; i++) { const c = dv.getUint8(o + i); if (!c) break; s += String.fromCharCode(c); } return s; };
  const vars = {};
  for (let i = 0; i < numVars; i++) {
    const o = i * 144;
    vars[str(vb, o + 16, 32)] = { type: vb.getInt32(o, true), offset: vb.getInt32(o + 4, true), unit: str(vb, o + 112, 32) };
  }
  const siBuf = new Uint8Array(await readRange(siOff, siLen));
  let si = ''; for (let i = 0; i < siBuf.length; i++) { if (!siBuf[i]) break; si += String.fromCharCode(siBuf[i]); }
  const meta = parseSessionInfo(si);

  for (const need of ['SessionTime', 'LapDistPct']) if (!vars[need]) throw new Error('Kanava puuttuu: ' + need);
  let n = Math.floor((fileSize - bufOff) / bufLen);
  if (recCountHdr > 0 && recCountHdr < n) n = recCountHdr;
  if (n < 2) throw new Error('Tiedostossa ei ole dataa');

  const ch = {
    t: ['SessionTime', Float64Array], p: ['LapDistPct', Float32Array], f: ['FuelLevel', Float32Array],
    pit: ['OnPitRoad', Uint8Array], on: ['IsOnTrack', Uint8Array], llt: ['LapLastLapTime', Float32Array],
    inc: ['PlayerCarMyIncidentCount', Int32Array], tt: [vars.TrackTempCrew ? 'TrackTempCrew' : 'TrackTemp', Float32Array]
  };
  const A = {}, V = {};
  for (const k in ch) { A[k] = new ch[k][1](n); V[k] = vars[ch[k][0]] || null; }
  if (!V.on) A.on.fill(1);
  const rd = (dv, o, v) => { switch (v.type) { case 0: case 1: return dv.getUint8(o + v.offset); case 2: case 3: return dv.getInt32(o + v.offset, true); case 4: return dv.getFloat32(o + v.offset, true); case 5: return dv.getFloat64(o + v.offset, true); } return 0; };
  const per = Math.max(1, Math.floor((16 << 20) / bufLen));
  for (let r0 = 0; r0 < n; r0 += per) {
    const cnt = Math.min(per, n - r0);
    const dv = new DataView(await readRange(bufOff + r0 * bufLen, cnt * bufLen));
    for (let j = 0; j < cnt; j++) {
      const o = j * bufLen, i = r0 + j;
      for (const k in V) if (V[k]) A[k][i] = rd(dv, o, V[k]);
    }
    if (onProgress) onProgress((r0 + cnt) / n);
  }

  // S/F crossings, interpolated on LapDistPct
  const X = [];
  for (let i = 1; i < n; i++) {
    const p0 = A.p[i - 1], p1 = A.p[i];
    if (p0 > 0.9 && p1 < 0.1 && A.on[i] && A.on[i - 1] && A.t[i] - A.t[i - 1] < 0.5) {
      const fr = (1 - p0) / (p1 + 1 - p0);
      X.push({ i, t: A.t[i - 1] + fr * (A.t[i] - A.t[i - 1]), f: A.f[i - 1] + fr * (A.f[i] - A.f[i - 1]) });
    }
  }
  const laps = []; let stint = 1, stintLap = 0, broken = 0, newStint = false;
  for (let k = 0; k + 1 < X.length; k++) {
    const a = X[k], b = X[k + 1];
    let gap = false, pit = false, refuel = false, ts = 0, tn = 0;
    for (let j = a.i; j <= b.i; j++) {
      if (j > a.i && (A.t[j] - A.t[j - 1] > 1 || !A.on[j])) gap = true;
      if (A.pit[j]) pit = true;
      if (j > a.i && A.f[j] - A.f[j - 1] > 0.3) refuel = true;
      if (V.tt) { ts += A.tt[j]; tn++; }
    }
    let time = b.t - a.t;
    if (gap || time < 20) { broken++; continue; }
    let official = false;
    if (V.llt) for (let j = b.i; j < Math.min(n, b.i + tickRate * 4); j++) { const v = A.llt[j]; if (v > 0 && Math.abs(v - time) < 0.5) { time = v; official = true; break; } }
    pit = pit || refuel;
    if (pit) { if (stintLap > 0) newStint = true; }
    else { if (newStint) { stint++; stintLap = 0; newStint = false; } stintLap++; }
    laps.push({ n: laps.length + 1, time: +time.toFixed(3), fuel: pit ? null : +(a.f - b.f).toFixed(3), f0: +a.f.toFixed(2), pit, inc: V.inc ? A.inc[b.i - 1] - A.inc[a.i] : null, temp: tn ? +(ts / tn).toFixed(1) : null, stint, stintLap: pit ? null : stintLap, official });
  }
  return {
    id: fileName + '|' + fileSize + '|' + (startDate || ''), fileName, size: fileSize, date: startDate,
    driver: meta.driver, team: meta.team, car: meta.car, track: meta.track, tankL: meta.tankL, maxL: meta.maxL, eventType: meta.eventType, bop: meta.bop,
    timeOfDay: meta.timeOfDay, simDate: meta.simDate, weather: meta.weather, skies: meta.skies,
    laps, broken
  };
}

function parseSessionInfo(si) {
  const g = (re, s = si) => { const m = s.match(re); return m ? m[1].trim() : null; };
  const idx = g(/DriverCarIdx:\s*(\d+)/);
  let driver = null, car = null, team = null, pw = NaN, wt = NaN, cf = NaN;
  const parts = si.split(/\n\s*-\s*CarIdx:\s*/);
  for (let i = 1; i < parts.length; i++) {
    const ci = parseInt(parts[i], 10);
    if (String(ci) === idx) {
      const e = parts[i].split(/\n(?=\S)/)[0];
      driver = g(/\n\s*UserName:\s*(.*)/, e); car = g(/\n\s*CarScreenName:\s*(.*)/, e); team = g(/\n\s*TeamName:\s*(.*)/, e);
      pw = parseFloat(g(/CarClassPowerAdjust:\s*([-\d.]+)/, e)); wt = parseFloat(g(/CarClassWeightPenalty:\s*([-\d.]+)/, e)); cf = parseFloat(g(/CarClassMaxFuelPct:\s*([-\d.]+)/, e));
      break;
    }
  }
  const tr = g(/TrackDisplayName:\s*(.*)/), cfg = g(/TrackConfigName:\s*(.*)/);
  const max = parseFloat(g(/DriverCarFuelMaxLtr:\s*([\d.]+)/)), pct = parseFloat(g(/DriverCarMaxFuelPct:\s*([\d.]+)/));
  return {
    driver: driver || 'Tuntematon', team, car: car || 'Tuntematon auto',
    track: [tr, cfg].filter(Boolean).join(' – ') || null,
    tankL: isFinite(max) ? +(max * (isFinite(pct) ? pct : 1)).toFixed(1) : null, maxL: isFinite(max) ? max : null,
    eventType: g(/EventType:\s*(.*)/),
    bop: { power: isFinite(pw) ? 100 + pw : null, weight: isFinite(wt) ? wt : null, fuel: isFinite(pct) ? +(pct * 100).toFixed(1) : (isFinite(cf) ? +(cf * 100).toFixed(1) : null) },
    timeOfDay: g(/TimeOfDay:\s*(.*)/), simDate: g(/\n\s*Date:\s*(.*)/), weather: g(/TrackWeatherType:\s*(.*)/), skies: g(/TrackSkies:\s*(.*)/)
  };
}
if (typeof module !== 'undefined') module.exports = { parseIbt, parseSessionInfo };
