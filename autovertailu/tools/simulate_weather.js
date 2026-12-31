// Coverage with two reference weathers: node tools/simulate_weather.js
// Two equal or unequal cars; suitability = 0.4 s shared by both weathers + 0.3 s specific to one weather.
const { analyse } = require('../src/analysis.js');
const N = +process.argv[2] || 1500;
const g = () => Math.sqrt(-2 * Math.log(1 - Math.random())) * Math.cos(2 * Math.PI * Math.random());
const q = (a, p) => [...a].sort((x, y) => x - y)[Math.floor(a.length * p)];
function run(nd, weathers, dA, dB) { // dA, dB = true gap of car B in ip / ilta
  const S = [];
  for (let d = 0; d < nd; d++) {
    const lv = 495 + 2 * g(), sh = { A: .4 * g(), B: .4 * g() };
    for (const w of weathers) for (const c of ['A', 'B']) {
      const m = lv + (w === 'ilta' ? -1.5 : 0) + (c === 'B' ? (w === 'ilta' ? dB : dA) : 0) + sh[c] + .3 * g();
      S.push({ driver: 'd' + d, car: c, w, kind: 'stint', laps: Array.from({ length: 5 }, (_, i) => ({ time: m + .12 * i + g() + (Math.random() < .05 ? 8 + 10 * Math.random() : 0), pit: false, stint: 1, stintLap: i + 1 })) });
    }
  }
  return analyse(S, { baseline: 'A' });
}
for (const nd of [2, 3, 4, 5]) for (const ws of [['ip'], ['ip', 'ilta']]) {
  let hit = 0; const cis = [];
  for (let i = 0; i < N; i++) { const r = run(nd, ws, 0, 0).rows.find(r => r.car === 'B'); cis.push(r.ci); if (Math.abs(r.delta) <= r.ci) hit++; }
  console.log(`${nd} kuskia, ${ws.length} keliä: väli ±${q(cis, .5).toFixed(2)}  osuu ${(100 * hit / N).toFixed(1)} %`);
}
for (const nd of [2, 3, 4, 5]) for (const ch of [0, 1.5]) {
  let hit = 0, det = 0; const cis = [];
  for (let i = 0; i < N; i++) { const c = run(nd, ['ip', 'ilta'], 0, ch).weather.find(r => r.car === 'B').change; cis.push(c.ci); if (Math.abs(c.delta - ch) <= c.ci) hit++; if (Math.abs(c.delta) > c.ci) det++; }
  console.log(`Kelimuutos ${ch} s, ${nd} kuskia: väli ±${q(cis, .5).toFixed(2)}  osuu ${(100 * hit / N).toFixed(1)} %  muutos todettu ${(100 * det / N).toFixed(1)} %`);
}
