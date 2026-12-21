// Simuloi tasavahvoja ja eri vahvuisia autoja ja mittaa, kuinka usein 95 %:n väli osuu oikeaan.
// Ajo: node tools/simulate.js
const path = require('path');
const { analyse } = require(path.join(__dirname, '..', 'src', 'analysis.js'));
let seed = 7; const rnd = () => (seed = seed * 16807 % 2147483647) / 2147483647;
const g = () => Math.sqrt(-2 * Math.log(rnd())) * Math.cos(2 * Math.PI * rnd());
function data({ nd, stints = 1, inter, d = 0, noise = 1, offs = 0.05 }) {
  const S = [];
  for (let k = 0; k < nd; k++) { const level = 495 + g() * 2;
    for (const [car, eff] of [['Aston', 0], ['Mercedes', d]]) { const fit = g() * inter;
      for (let q = 0; q < stints; q++) S.push({ driver: 'D' + k, car, kind: 'stint', laps: Array.from({ length: 7 }, (_, i) =>
        ({ time: level + eff + fit + 0.12 * i + g() * noise + (rnd() < offs ? 8 + rnd() * 10 : 0), pit: false, stint: 1, stintLap: i + 1 })) }); } }
  return S;
}
function run(o, N = 3000) {
  let hit = 0, flag = 0; const w = [];
  for (let i = 0; i < N; i++) { const r = analyse(data(o), { baseline: 'Aston' }).rows.find(r => r.car === 'Mercedes');
    if (Math.abs(r.delta - (o.d || 0)) <= r.ci) hit++; if (/^(Nopeampi|Hitaampi)$/.test(r.verdict)) flag++; w.push(r.ci); }
  w.sort((a, b) => a - b);
  return `väli ±${w[N / 2].toFixed(2)} (${w[N * 0.1].toFixed(2)}–${w[N * 0.9].toFixed(2)})  osuu ${(hit / N * 100).toFixed(1)} %  ero todettu ${(flag / N * 100).toFixed(1)} %`;
}
for (const inter of [0.3, 0.5, 0.8]) for (const nd of [2, 3, 4, 5]) for (const stints of [1, 2])
  console.log(`sopivuusvaihtelu ${inter} s, ${nd} kuskia, ${stints} stintti(ä), tasavahvat: ${run({ nd, stints, inter })}`);
