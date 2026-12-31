// iRacing .ibt parser: reads only the channels needed for lap / fuel analysis.
// readRange(start, length) -> Promise<ArrayBuffer>
// Text bytes read as Latin-1 -> real text. iRacing files use Windows-1252, but UTF-8 is accepted too.
// Works run by run on the non-ASCII bytes and leaves already correct text alone, so it can be repeated.
function fixText(s) {
  return typeof s !== 'string' ? s : s.replace(/[\x80-\xff]+/g, r => {
    const b = Uint8Array.from(r, c => c.charCodeAt(0));
    try { return new TextDecoder('utf-8', { fatal: true }).decode(b); } catch (e) { return new TextDecoder('windows-1252').decode(b); }
  });
}
// Döttinger Höhe on Gesamtstrecke 24h as lap fractions: flat out all the way, before the braking for Hohenrain
const STRAIGHT = [0.880, 0.965];
// speed trace: one point per TRACE_STEP metres, two base-36 characters each, resolution 0.25 km/h
const TRACE_STEP = 25;
const packSpeed = v => Math.max(0, Math.min(1295, Math.round(v * 4))).toString(36).padStart(2, '0');
const unpackTrace = s => (s.match(/../g) || []).map(x => parseInt(x, 36) / 4);
// minisector times: NMINI equal parts of the lap (100 m), milliseconds, three base-36 characters each
const NMINI = 252;
const packMs = a => a.map(t => Math.max(0, Math.min(46655, Math.round(t * 1000))).toString(36).padStart(3, '0')).join('');
const unpackMs = s => (s.match(/.../g) || []).map(x => parseInt(x, 36) / 1000);
const hash = s => { let a = 0xdeadbeef, b = 0x41c6ce57; for (let i = 0; i < s.length; i++) { const c = s.charCodeAt(i); a = Math.imul(a ^ c, 2654435761); b = Math.imul(b ^ c, 1597334677); } a = Math.imul(a ^ a >>> 16, 2246822507) ^ Math.imul(b ^ b >>> 13, 3266489909); b = Math.imul(b ^ b >>> 16, 2246822507) ^ Math.imul(a ^ a >>> 13, 3266489909); return ((b >>> 0).toString(36) + (a >>> 0).toString(36)).slice(0, 12); };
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
  const meta = parseSessionInfo(fixText(si));

  for (const need of ['SessionTime', 'LapDistPct']) if (!vars[need]) throw new Error('Kanava puuttuu: ' + need);
  let n = Math.floor((fileSize - bufOff) / bufLen);
  if (recCountHdr > 0 && recCountHdr < n) n = recCountHdr;
  if (n < 2) throw new Error('Tiedostossa ei ole dataa');

  const ch = {
    t: ['SessionTime', Float64Array], p: ['LapDistPct', Float32Array], f: ['FuelLevel', Float32Array],
    pit: ['OnPitRoad', Uint8Array], on: ['IsOnTrack', Uint8Array], llt: ['LapLastLapTime', Float32Array],
    inc: ['PlayerCarMyIncidentCount', Int32Array], tt: [vars.TrackTempCrew ? 'TrackTempCrew' : 'TrackTemp', Float32Array],
    v: ['Speed', Float32Array], pa: ['PlayerCarPowerAdjust', Float32Array], wp: ['PlayerCarWeightPenalty', Float32Array]
  };
  // tyre tread left, 12 zones, and the distance on the tyres
  const WZ = ['LF', 'RF', 'LR', 'RR'].flatMap(c => ['L', 'M', 'R'].map(z => c + 'wear' + z)), hasW = !!vars.LFodometer && WZ.every(x => vars[x]);
  if (hasW) { WZ.forEach((x, i) => ch['w' + i] = [x, Float32Array]); ch.odo = ['LFodometer', Float32Array]; }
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
  const onStraight = /gesamtstrecke 24h/i.test(meta.track || '');
  const at = (a, b, q) => { for (let j = a; j < b; j++) if (A.p[j] <= q && A.p[j + 1] > q) return A.t[j] + (q - A.p[j]) / (A.p[j + 1] - A.p[j]) * (A.t[j + 1] - A.t[j]); return null; };
  const laps = [], span = []; let stint = 1, stintLap = 0, broken = 0, newStint = false;
  for (let k = 0; k + 1 < X.length; k++) {
    const a = X[k], b = X[k + 1];
    let gap = false, pit = false, refuel = false, ts = 0, tn = 0, vm = 0;
    for (let j = a.i; j <= b.i; j++) {
      if (j > a.i && (A.t[j] - A.t[j - 1] > 1 || !A.on[j])) gap = true;
      if (A.pit[j]) pit = true;
      if (j > a.i && A.f[j] - A.f[j - 1] > 0.3) refuel = true;
      if (V.tt) { ts += A.tt[j]; tn++; }
      if (A.v[j] > vm) vm = A.v[j];
    }
    let time = b.t - a.t;
    if (gap || time < 20) { broken++; continue; }
    let official = false;
    if (V.llt) for (let j = b.i; j < Math.min(n, b.i + tickRate * 4); j++) { const v = A.llt[j]; if (v > 0 && Math.abs(v - time) < 0.5) { time = v; official = true; break; } }
    pit = pit || refuel;
    if (pit) { if (stintLap > 0) newStint = true; }
    else { if (newStint) { stint++; stintLap = 0; newStint = false; } stintLap++; }
    let vs = null;
    if (V.v && !pit && onStraight && meta.lenM) {
      const t0 = at(a.i, b.i - 1, STRAIGHT[0]), t1 = at(a.i, b.i - 1, STRAIGHT[1]);
      if (t0 != null && t1 > t0) vs = (STRAIGHT[1] - STRAIGHT[0]) * meta.lenM / (t1 - t0) * 3.6;
    }
    let ms = null;
    if (!pit && onStraight) {
      ms = []; let j = a.i, t0 = a.t;
      for (let k = 1; k <= NMINI; k++) {
        const q = k / NMINI; let t = b.t;
        if (k < NMINI) { while (j < b.i - 1 && A.p[j] < q) j++; const p0 = j > a.i ? A.p[j - 1] : 0, s0 = j > a.i ? A.t[j - 1] : a.t, dp = A.p[j] - p0; t = dp > 0 ? s0 + Math.min(1, Math.max(0, (q - p0) / dp)) * (A.t[j] - s0) : A.t[j]; }
        ms.push(Math.max(0, t - t0)); t0 = Math.max(t, t0);
      }
    }
    span.push([a.i, b.i]);
    laps.push({ n: laps.length + 1, time: +time.toFixed(3), fuel: pit ? null : +(a.f - b.f).toFixed(3), f0: +a.f.toFixed(2), pit, inc: V.inc ? A.inc[b.i - 1] - A.inc[a.i] : null, temp: tn ? +(ts / tn).toFixed(1) : null, stint, stintLap: pit ? null : stintLap, official, ...(V.v && !pit ? { v: +(vm * 3.6).toFixed(1), vs: vs == null ? null : +vs.toFixed(1) } : {}), ...(ms ? { ms: packMs(ms) } : {}) });
  }
  // speed trace of the best lap, for comparisons added later
  let trace = null; const bi = laps.reduce((m, l, i) => l.pit ? m : m < 0 || l.time < laps[m].time ? i : m, -1);
  if (V.v && bi >= 0 && meta.lenM) {
    const [i0, i1] = span[bi], N = Math.floor(meta.lenM / TRACE_STEP); let j = i0, out = '';
    for (let k = 0; k < N; k++) { const q = k * TRACE_STEP / meta.lenM; while (j < i1 - 1 && A.p[j] < q) j++; out += packSpeed(A.v[j] * 3.6); }
    trace = { lap: laps[bi].n, step: TRACE_STEP, v: out };
  }
  // iRacing measures the tread only when the car comes to its own pit stall, so the value jumps there.
  // tw: one item per reading, d = laps on the tyres since the previous reading, u = tread used in %, 12 zones
  let tw;
  if (hasW && meta.lenM) {
    tw = []; const k = Math.max(...WZ.map((_, i) => A['w' + i][0])) <= 1.001 ? 100 : 1, at = j => WZ.map((_, i) => A['w' + i][j] * k);
    let w0 = at(0), o0 = A.odo[0];
    for (let j = 1; j < n; j++) {
      if (!WZ.some((_, i) => Math.abs(A['w' + i][j] * k - w0[i]) > 0.05)) continue;
      const w = at(j), o = Math.max(A.odo[j], A.odo[j - 1]), same = o >= o0 && w.every((x, i) => x <= w0[i] + 0.05), d = (same ? o - o0 : o) / meta.lenM;
      if (d >= 0.5 && w.every(x => x > 0)) tw.push({ d: +d.toFixed(2), u: w.map((x, i) => +Math.max(0, (same ? w0[i] : 100) - x).toFixed(2)) });
      w0 = w; o0 = A.odo[j];
    }
  }
  // BoP from telemetry (garage BoP also in test drive); YAML values as fallback
  if (V.pa || V.wp) {
    let pa = V.pa ? A.pa[n - 1] : null; if (pa != null && pa !== 0 && Math.abs(pa) < 0.2) pa *= 100;
    if (pa != null) meta.bop.power = +(100 + pa).toFixed(2);
    if (V.wp) meta.bop.weight = +A.wp[n - 1].toFixed(1);
    meta.bop.fromTelemetry = true;
  }
  let fStart = null; for (let i = 0; i < n; i++) if (A.on[i]) { fStart = A.f[i]; break; }
  return {
    fuelStart: fStart != null ? +fStart.toFixed(1) : null,
    id: fileName + '|' + fileSize + '|' + (startDate || ''), fileName, size: fileSize, date: startDate,
    driver: meta.driver, team: meta.team, car: meta.car, track: meta.track, tankL: meta.tankL, maxL: meta.maxL, eventType: meta.eventType, bop: meta.bop,
    wx: meta.wx, timeOfDay: meta.timeOfDay, simDate: meta.simDate, weather: meta.weather, skies: meta.skies,
    wing: meta.wing, setup: meta.setup, ...(tw ? { tw } : {}), trace, laps, broken
  };
}

// Garage setup. h identifies the adjustments themselves, hf the values that also move with the fuel load
// (ride heights, corner weights). Skipped: tyre wear and temperatures, calculators, lights and dash, and what
// the driver changes while driving (brake bias, ABS, TC, throttle map).
const SETUP_SKIP = /^(UpdateCount|FuelLevel|FuelFill.*|Last.*|TreadRemaining|.*Bias|Abs.*|Tc.*|Tract.*|Throttle.*|.*(Display|Dash|Light|Led|Color|EngineMap|FuelMap|FuelMix).*)$/i;
const SETUP_FUEL = /^(CornerWeight|.*RideHeight|FWt.*|FrontWeight.*|CrossWeight|.*SplitterHeight|.*RhAtSpeed|.*Downforce|BumpRubberGap|.*ShockDefl.*|.*SpringDefl.*|.*SpringGap.*)$/i;
function parseSetup(si, g) {
  const i = si.search(/\nCarSetup:/); if (i < 0) return null;
  const v = {}, f = [], path = []; let fuel = null;
  for (const line of si.slice(i + 1).split('\n').slice(1)) {
    const m = /^( +)([^:]+):[ \t]*(.*?)[ \t\r]*$/.exec(line); if (!m) { if (/^\S/.test(line)) break; continue; }
    const d = m[1].length; path.length = Math.min(path.length, d - 1); path[d - 1] = m[2];
    if (m[3] === '') continue;
    if (/^FuelLevel$/i.test(m[2])) fuel = m[3];
    if (SETUP_SKIP.test(m[2]) || path.some(x => /Calc/i.test(x || ''))) continue;
    const key = path.slice(-2).filter(Boolean).join('.');
    if (SETUP_FUEL.test(m[2])) f.push(key + '=' + m[3]);
    v[path.filter(Boolean).join('.')] = m[3];
  }
  const adj = Object.entries(v).filter(([k]) => !SETUP_FUEL.test(k.split('.').pop()));
  if (!adj.length) return null;
  const file = g(/\n[ \t]*DriverSetupName:[ \t]*(.*)/) || '';
  return { name: file.split(/[\\/]/).pop().replace(/\.sto$/i, '') || null, mod: g(/DriverSetupIsModified:[ \t]*(\d)/) === '1', h: hash(adj.map(([k, x]) => k + '=' + x).join('|')), hf: hash(f.join('|')), fuel, v };
}
function parseSessionInfo(si) {
  const g = (re, s = si) => { const m = s.match(re); return m ? m[1].trim() : null; };
  const di = si.search(/\n Drivers:/);
  const dsec = di >= 0 ? si.slice(di) : si;
  const idx = g(/DriverCarIdx:[ \t]*(\d+)/);
  let driver = null, car = null, team = null, pw = NaN, wt = NaN, cf = NaN;
  const parts = dsec.split(/\n[ \t]*-[ \t]*CarIdx:[ \t]*/);
  for (let i = 1; i < parts.length; i++) {
    const ci = parseInt(parts[i], 10);
    if (String(ci) === idx) {
      const e = parts[i].split(/\n(?=\S)/)[0];
      driver = g(/\n[ \t]*UserName:[ \t]*(.*)/, e); car = g(/\n[ \t]*CarScreenName:[ \t]*(.*)/, e); team = g(/\n[ \t]*TeamName:[ \t]*(.*)/, e);
      pw = parseFloat(g(/CarClassPowerAdjust:[ \t]*([-\d.]+)/, e)); wt = parseFloat(g(/CarClassWeightPenalty:[ \t]*([-\d.]+)/, e)); cf = parseFloat(g(/CarClassMaxFuelPct:[ \t]*([-\d.]+)/, e));
      break;
    }
  }
  const tr = g(/TrackDisplayName:[ \t]*(.*)/), cfg = g(/TrackConfigName:[ \t]*(.*)/);
  // rear wing from the setup itself (Chassis), not from the aero calculator page above it
  const cs = si.slice(Math.max(0, si.search(/\nCarSetup:/))), ch = cs.search(/\n Chassis:/);
  const wre = /\n[ \t]+(?:Rear)?Wing(?:Angle|Setting|Position)?:[ \t]*(\S.*)/, wing = (ch >= 0 && g(wre, cs.slice(ch))) || (si.search(/\nCarSetup:/) >= 0 ? g(wre, cs) : null);
  const len = parseFloat(g(/TrackLength:[ \t]*([\d.]+)/));
  const max = parseFloat(g(/DriverCarFuelMaxLtr:[ \t]*([\d.]+)/)), pct = parseFloat(g(/DriverCarMaxFuelPct:[ \t]*([\d.]+)/));
  return {
    driver: driver || 'Tuntematon', team, car: car || 'Tuntematon auto',
    track: [tr, cfg].filter(Boolean).join(' – ') || null,
    tankL: isFinite(max) ? +(max * (isFinite(pct) ? pct : 1)).toFixed(1) : null, maxL: isFinite(max) ? max : null,
    wing: wing ? wing.replace(/[ \t]*(degrees|deg)\b/, '°').replace(/(\d)\.0(?=°|$)/, '$1').replace('.', ',') : null, lenM: isFinite(len) ? len * 1000 : null, setup: parseSetup(si, g),
    eventType: g(/EventType:[ \t]*(.*)/),
    bop: { power: isFinite(pw) ? 100 + pw : null, weight: isFinite(wt) ? wt : null, fuel: isFinite(pct) ? +(pct * 100).toFixed(1) : (isFinite(cf) ? +(cf * 100).toFixed(1) : null) },
    wx: {
      type: g(/\n[ \t]+WeatherType:[ \t]*(.*)/), skies: g(/\n[ \t]+Skies:[ \t]*(.*)/),
      temp: parseFloat(g(/WeatherTemp:[ \t]*([-\d.]+)/)), hum: parseFloat(g(/\n[ \t]+RelativeHumidity:[ \t]*([\d.]+)/)),
      wind: parseFloat(g(/\n[ \t]+WindSpeed:[ \t]*([\d.]+)/)), windDir: g(/\n[ \t]+WindDirection:[ \t]*(.*)/),
      rubber: g(/SessionTrackRubberState:[ \t]*(.*)/), cleanup: g(/TrackCleanup:[ \t]*(\d)/)
    },
    timeOfDay: g(/TimeOfDay:[ \t]*(.*)/), simDate: g(/\n[ \t]*Date:[ \t]*(.*)/), weather: g(/TrackWeatherType:[ \t]*(.*)/), skies: g(/TrackSkies:[ \t]*(.*)/)
  };
}
if (typeof module !== 'undefined') module.exports = { parseIbt, parseSessionInfo, fixText, unpackTrace, packMs, unpackMs };
