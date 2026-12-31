// How often equal cars or setups look different, by section: node tools/simulate_sectors.js
const { analyse, sectors, SEG } = require('../src/analysis.js');
const N = +process.argv[2] || 400;
const g = () => Math.sqrt(-2 * Math.log(1 - Math.random())) * Math.cos(2 * Math.PI * Math.random());
const len = SEG.map((s, i) => (SEG[(i + 1) % SEG.length][0] - s[0] + 1) % 1), segOf = m => { const p = (m + .5) / 252; let i = SEG.length - 1; while (i >= 0 && p < SEG[i][0]) i--; return i < 0 ? SEG.length - 1 : i; };
const cnt = Array(25).fill(0); for (let m = 0; m < 252; m++) cnt[segOf(m)]++;
function runs(nd, comps, effect) { // comps: [car¦setup], effect: true gap per section for the last one
  const S = [];
  for (let d = 0; d < nd; d++) {
    const lv = 495 + 2 * g(), carFit = {};
    for (const c of comps) {
      const car = c.split('¦')[0], cf = carFit[car] = carFit[car] || len.map(l => .3 * Math.sqrt(l) * g()), sf = len.map(l => Math.hypot(.265, .3) * Math.sqrt(l) * g());
      const laps = Array.from({ length: 7 }, (_, i) => {
        const off = Math.random() < .05 ? Math.floor(Math.random() * 25) : -1;
        const seg = len.map((l, k) => l * lv + cf[k] + sf[k] + (c === comps.at(-1) ? effect[k] : 0) + Math.sqrt(l) * g() + .12 * l * i + (k === off ? 8 : 0));
        const ms = Array.from({ length: 252 }, (_, m) => { const k = segOf(m); return seg[k] / cnt[k]; });
        return { time: seg.reduce((a, b) => a + b), pit: false, stint: 1, stintLap: i + 1, ms };
      });
      S.push({ id: d + c, driver: 'd' + d, car: c, kind: 'stint', laps });
    }
  }
  return S;
}
for (const [name, comps] of [['kaksi autoa', ['A', 'B']], ['saman auton kaksi setupia', ['A¦x', 'A¦y']], ['kolme autoa, 2 setupia', ['A¦x', 'A¦y', 'B¦x', 'B¦y', 'C¦x']]])
  for (const nd of [2, 3, 5]) for (const eff of [0, .4]) {
    let any = 0, one = 0, cov = 0, type = 0, hit = 0; const w = [], wt = [], wl = []; const E = len.map((_, k) => k === 23 ? eff : 0), c = comps.at(-1);
    for (let i = 0; i < N; i++) {
      const S = runs(nd, comps, E), X = sectors(S, { baseline: comps[0], kind: 'stint' }).by[c], r = analyse(S, { baseline: comps[0] }).rows.find(r => r.car === c);
      const f = X.seg.filter((s, k) => k !== 23 || !eff); if (f.some(s => Math.abs(s.d) > s.all)) any++; one += f.filter(s => Math.abs(s.d) > s.ci).length / f.length;
      if (Math.abs(X.seg[23].d) > X.seg[23].all) hit++; cov += Object.values(X.type).filter(t => Math.abs(t.d) > t.ci).length / 4; w.push(X.seg[23].all); wt.push(X.type.h.ci); wl.push(r.ci);
    }
    const md = a => a.sort((x, y) => x - y)[a.length >> 1].toFixed(2);
    console.log(`${name}, ${nd} kuskia, ${eff ? 'T40-suoralla ero 0,4 s' : 'ei eroja'}: väärä "mitattava" jossain osuudessa ${(100 * any / N).toFixed(1)} %, "suuntaa antava" per osuus ${(100 * one / N).toFixed(1)} %, ${eff ? `ero löytyi ${(100 * hit / N).toFixed(0)} %` : `väärä mutkatyyppi ${(100 * cov / N).toFixed(1)} %`} | väli T40-suora ±${md(w)}, hitaat ±${md(wt)}, kierros ±${md(wl)}`);
  }
