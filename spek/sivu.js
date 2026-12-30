/* Spekkaus: näkymä. Data luetaan paikallisista tiedostoista ja säilytetään tämän selaimen IndexedDB:ssä. */
{
const $ = i => document.getElementById(i), Q = Spek, esc = s => String(s ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
const f = (x, d = 1) => x == null ? '–' : x.toFixed(d).replace('.', ','), sg = (x, d = 1) => x == null ? '–' : (+x.toFixed(d) > 0 ? '+' : +x.toFixed(d) < 0 ? '−' : '±') + f(Math.abs(x), d);
const lt = (s, d = 1) => { if (s == null) return '–'; const k = 10 ** d, v = Math.round(s * k) / k; return `${Math.floor(v / 60)}:${f(v % 60, d).padStart(d ? 3 + d : 2, '0')}` };
const hm = t => new Date(t * 1000).toLocaleTimeString('fi-FI', { hour: '2-digit', minute: '2-digit' }), dd = s => { const [y, m, d] = s.split('-'); return `${+d}.${+m}.${y}` };
const PRESET = { 252: [1771, 3849, 5413, 7678, 10117, 12003, 14940, 16856, 18506, 20545, 24193] };   // vain esimerkkidatalle; oikea data tuo rajat mukanaan
let touched = {}, checked = 0, alive = 0, gone = new Set(), saved = false, wasEmpty = null;
let ROS = [], who = () => null;
let files = {}, laps = [], tracks = {}, isDemo = false, mode = 0, sel = -1, dir = null, timer = null, shown = null, V = null, LINES = [];
const pref = (k, v) => { try { if (v === undefined) return localStorage.getItem('spek.' + k); localStorage.setItem('spek.' + k, v) } catch (e) { return null } };

/* ---------- RT24h-luokat (lista vain tässä selaimessa) ---------- */
const GR = [['', 'Kaikki'], ['Pro|Pro-Am', 'Pro + Pro-Am'], ['Rataketut|Aloittelijat', 'Rataketut + Aloittelijat']];
const klass = d => isDemo ? null : who(d), inGrp = l => { const g = $('grp').value; return !g || isDemo || g.split('|').includes(klass(l.d)?.k) };
function useRos(text) { ROS = Q.roster(text || ''); who = Q.lookup(ROS); $('rosT').value = ROS.map(r => [r.n, r.k, r.t].filter(Boolean).join('; ')).join('\n'); $('rosn').textContent = ROS.length ? `(${ROS.length} kuskia)` : '(tyhjä)'; const v = $('grp').value; $('grp').innerHTML = [...GR, ...Q.KL.filter(k => ROS.some(r => r.k === k)).map(k => [k, k])].map(([k, t]) => `<option value="${k}">${t}</option>`).join(''); $('grp').value = v; if ($('grp').selectedIndex < 0) $('grp').value = '' }
const sub = d => { const r = klass(d); return r?.t ? `<span class="rt">${esc(r.t)}</span>` : '' };

/* ---------- tallennus ---------- */
const db = () => new Promise((ok, no) => { const r = indexedDB.open('spek', 1); r.onupgradeneeded = () => { r.result.createObjectStore('files'); r.result.createObjectStore('meta') }; r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error) });
async function idb(store, how, fn) { try { const d = await db(); return await new Promise((ok, no) => { const t = d.transaction(store, how), r = fn(t.objectStore(store)); t.oncomplete = () => { ok(r?.result); d.close() }; t.onerror = () => { no(t.error); d.close() } }) } catch (e) { return null } }
const save = (n, text) => idb('files', 'readwrite', s => s.put(text, n));

/* ---------- lukeminen ---------- */
const say = t => { $('err').textContent = t || '' };
function put(name, text) { const p = Q.parse(text); if (!p.ok) return false; files[name] = { laps: p.laps, size: text.length, ses: p.ses, cars: p.cars }; return true }
async function add(list) {
  const bad = []; if (isDemo) { files = {}; isDemo = false; touched = {} }
  for (const x of list) { gone.delete(x.name); const text = await x.text(); if (put(x.name, text)) { if (await save(x.name, text) === null) say('Tiedostoa ei voitu tallentaa selaimeen. Data näkyy nyt, mutta häviää, kun suljet sivun.') } else bad.push(x.name) }
  if (bad.length) say(`Ei kierroslokia: ${bad.join(', ')}. Valitse tiedosto, jonka nimen lopussa on _laps.jsonl.`);
  keepGone(); await refresh()
}
const keepGone = () => idb('meta', 'readwrite', s => s.put([...gone], 'gone'));
async function refresh() {
  laps = Q.merge(Object.values(files).map(x => x.laps));
  for (const t of Q.uniq(laps.map(l => l.ses.tid))) if (!(t in tracks)) { try { const r = await fetch(`../core/tracks/${t}.json`); tracks[t] = r.ok ? await r.json() : null } catch (e) { tracks[t] = null } }
  fill(); draw()
}
/* Kansion seuranta: luetaan vain muuttuneet _laps.jsonl-tiedostot 20 s välein */
const seen = {};
async function poll() {
  if (!dir || isDemo) return; const d = dir; let ch = false, bad = null, newest = null;
  try {
    for await (const h of d.values()) {
      if (h.kind !== 'file') continue; if (/^iracing_.*\d\.jsonl$/.test(h.name) && (!newest || h.name > newest.name)) newest = h;
      if (!h.name.endsWith('_laps.jsonl') || gone.has(h.name)) continue;
      try { const x = await h.getFile(), id = x.size + '|' + x.lastModified; if (seen[h.name] === id) continue; const text = await x.text(); if (d !== dir) return; seen[h.name] = id; if (put(h.name, text)) { save(h.name, text); ch = true } } catch (e) { bad = e }
    }
    if (newest) try { alive = (await newest.getFile()).lastModified } catch (e) { }
    checked = Date.now()
  } catch (e) { bad = e }
  if (d !== dir) return; if (bad?.name === 'NotAllowedError') { dir = null; clearInterval(timer) }
  if (ch) await refresh(); else status();
  say(!bad ? '' : bad.name === 'NotAllowedError' ? 'Selain ei enää saa lukea kansiota. Paina Jatka seurantaa.' : 'Osaa lokista ei voitu lukea. Yritetään uudelleen 20 sekunnin päästä.')
}
async function follow(h) { if (isDemo) { files = {}; isDemo = false; touched = {} } dir = h; saved = true; clearInterval(timer); for (const k in seen) delete seen[k]; await poll(); timer = setInterval(poll, 20000); idb('meta', 'readwrite', s => s.put(h, 'dir')); refresh() }
async function pickDir() {
  if (!window.showDirectoryPicker) { $('nodir').hidden = false; return $('fi').click() }
  try { const old = await idb('meta', 'readonly', s => s.get('dir')); if (old && !dir && old.requestPermission && await old.requestPermission({ mode: 'read' }) === 'granted') return follow(old); await follow(await window.showDirectoryPicker({ id: 'lokit', mode: 'read' })) } catch (e) { if (e.name !== 'AbortError') say('Kansiota ei voitu avata: ' + e.message) }
}
async function demo() { say(''); if (!tracks[252]) tracks[252] = await (await fetch('../core/tracks/252.json')).json(); dir = null; clearInterval(timer); files = {}; isDemo = true; touched = {}; for (const x of Q.demo(tracks[252], PRESET[252])) put(x.name, x.text); await refresh() }

/* ---------- valinnat ---------- */
const opts = (el, A, keep) => { const v = keep ?? el.value, h = A.map(([k, t, g]) => ({ k: String(k), t, g })); let g = null, s = ''; for (const o of h) { if (o.g !== g) { s += (g ? '</optgroup>' : '') + (o.g ? `<optgroup label="${esc(o.g)}">` : ''); g = o.g } s += `<option value="${esc(o.k)}">${esc(o.t)}</option>` } el.innerHTML = s + (g ? '</optgroup>' : ''); if (h.some(o => o.k === v)) el.value = v; return h };
const top = (A, k) => { const n = {}; A.forEach(x => n[k(x)] = (n[k(x)] || 0) + 1); return Object.entries(n).sort((a, b) => b[1] - a[1]) };
const carKey = l => 'c:' + l.num + '|' + l.team;
function fill() {
  const has = laps.length > 0; $('app').hidden = !has; $('start').hidden = has; $('demo').hidden = !isDemo; if (wasEmpty !== !has) { wasEmpty = !has; $('help').open = !has }
  if (!has) return;
  const last = laps[laps.length - 1], T = top(laps, l => l.ses.tid), auto = (id, v) => touched[id] ? undefined : String(v);   // valinnat seuraavat uusinta sessiota, kunnes käyttäjä vaihtaa ne itse
  opts($('trk'), T.map(([k]) => { const s = laps.find(l => String(l.ses.tid) === k).ses; return [k, [s.track, s.cfg].filter(Boolean).join(' ')] }), auto('trk', last.ses.tid)); $('trkL').hidden = T.length < 2;
  let L = laps.filter(l => String(l.ses.tid) === $('trk').value); const now = L.filter(l => l.day === L[L.length - 1].day);
  const C = top(L, l => l.cls), C1 = top(now, l => l.cls); opts($('cls'), C.map(([k]) => [k, k || 'Ei luokkaa']), auto('cls', (C1.find(c => /gt3/i.test(c[0])) || C1[0])[0])); $('clsL').hidden = C.length < 2; L = L.filter(l => l.cls === $('cls').value);
  const D = Q.uniq(L.map(l => l.day)).sort(); opts($('eve'), [...(D.length > 1 ? [['', 'Kaikki illat']] : []), ...D.map(d => [d, dd(d)])], auto('eve', D.length > 1 ? '' : D[0]));
  $('grpL').hidden = !ROS.length || isDemo; L = L.filter(inGrp);
  const wet = L.some(l => l.wet >= 3), dry = L.some(l => !(l.wet >= 3)); $('wetL').hidden = !(wet && dry); if (L.length && !dry) $('wet').value = 'm'; else if (!wet) $('wet').value = 'k';
  const M = top(L.filter(l => !l.pit), l => l.car), K = top(L.filter(l => !l.pit), carKey).map(([k]) => { const l = L.find(l => carKey(l) === k); return [k, `#${l.num} ${l.team}`, 'Autot'] }).sort((a, b) => a[1].localeCompare(b[1], 'fi', { numeric: true }));
  const A = [...M.map(([k]) => ['m:' + k, k, 'Mallit']), ...K], own = $('own').value || pref('own'), cmp = $('cmp').value || pref('cmp');
  opts($('own'), A, own); opts($('cmp'), A, cmp); if ($('cmp').value === $('own').value && (!touched.cmp || !A.some(a => a[0] === cmp)) && M.length > 1) $('cmp').value = 'm:' + M.find(m => 'm:' + m[0] !== $('own').value)[0]
}
function waiting() {   // loki on auki, mutta yhtään täyttä kierrosta ei vielä ole
  const x = Object.values(files).filter(x => x.ses).sort((a, b) => b.ses._t - a.ses._t)[0], el = $('wait'); el.hidden = !x || laps.length > 0; if (el.hidden) return;
  el.innerHTML = `<b>Bridge lukee sessiota: ${esc([x.ses.track, x.ses.type].filter(Boolean).join(', '))}.</b> ${x.cars.length ? `Autoja ${x.cars.length}: ${x.cars.map(c => `#${esc(c.num)} ${esc(c.cs || c.car)}`).join(', ')}.` : 'Autoja ei vielä näy.'} Ensimmäiset tulokset tulevat, kun joku on ajanut pitistä lähdön jälkeen yhden täyden kierroksen maaliviivalta maaliviivalle.` }
const live = () => !!dir && !isDemo && laps.length > 0 && Date.now() - laps[laps.length - 1]._t * 1000 < 2 * 36e5;
function status() {
  waiting(); const L = laps.length ? laps[laps.length - 1] : null, t = x => hm(x / 1000), old = dir && alive && checked - alive > 12e4;
  $('stat').textContent = isDemo ? '' : [dir ? `Seurataan kansiota ${dir.name}, luettu klo ${t(checked)}` : 'Seuranta ei ole päällä', L ? `viimeisin kierros ${dd(L.day).replace(/\d{4}$/, '')} klo ${hm(L._t)}` : dir ? 'ei vielä kierroksia' : '', old ? `⚠ Bridge ei ole kirjoittanut lokiin klo ${t(alive)} jälkeen` : ''].filter(Boolean).join(' · ');
  if (!dir && !L) $('stat').textContent = ''; $('cont').hidden = !(saved && !dir && !isDemo && window.showDirectoryPicker);
  $('lead').hidden = !!dir; $('dir1').textContent = $('dir2').textContent = dir ? 'Vaihda kansio' : 'Seuraa lokit-kansiota'; $('dir1').classList.toggle('main', !dir);
  const w = $(live() ? 'sdTop' : 'sdMid'); if ($('sdS').parentNode !== w) w.append($('sdS'))
}

/* ---------- näkymä ---------- */
function draw() {
  status(); if (!laps.length) return; const fo = document.activeElement, fk = fo?.dataset?.i != null && $('se').contains(fo) ? `#se [data-i="${fo.dataset.i}"]` : fo?.dataset?.k && fo.closest('table') ? `#${fo.closest('table').id} tr[data-k="${CSS.escape(fo.dataset.k)}"]` : null;
  const tj = tracks[$('trk').value], e = $('eve').value, wm = $('wet').value === 'm', raw = laps.filter(l => String(l.ses.tid) === $('trk').value && l.cls === $('cls').value && (!e || l.day === e) && (l.wet >= 3) === wm && inGrp(l));
  const L = Q.clean(raw), F0 = L.length ? Q.fit(L) : null, F = $('fix').checked ? F0 : null;
  const pa = $('own').value, pb = $('cmp').value, nm = v => $('own').querySelector(`option[value="${CSS.escape(v)}"]`)?.textContent || '', of = v => L.filter(l => v[0] === 'm' ? l.car === v.slice(2) : carKey(l) === v);
  const each = pa[0] === 'c' || pb[0] === 'c', FC = F && each ? { ...F, relI: 0 } : F; $('fixn').textContent = !F0 ? '' : fixText(F0, F) + (each ? ' Yksittäisen auton vertailussa iRatingia ei vakioida.' : '');
  const D0 = ROS.length && !isDemo ? Q.uniq(laps.filter(l => String(l.ses.tid) === $('trk').value && l.cls === $('cls').value && (!e || l.day === e)).map(l => l.d)).filter(d => !klass(d)) : [];
  $('grpn').textContent = ($('grp').value && !isDemo ? 'Luokkarajaus koskee vertailua, malleja, kilpailijoita ja pitkiä ajoja. Standings näyttää kaikki. ' : '') + (D0.length ? `Luokkalistalta puuttuu: ${D0.join(', ')}.` : '');
  const la = of(pa), lb = of(pb), na = nm(pa), nb = nm(pb), no = !la.length || !lb.length, same = pa === pb, T = Q.track(L.length ? L : raw.length ? raw : laps, tj);
  const DA = no ? [] : Q.drivers(la, T, FC, true, pa[0] === 'c'), DB = no ? [] : Q.drivers(lb, T, FC, true, pb[0] === 'c'), R = no || same ? null : Q.compare(DA, DB, T);
  V = { T, R, each, na, nb, PA: R && Q.profile(DA, T), PB: R && Q.profile(DB, T) };
  standings(pa, pb, e); head(no, same, la, lb, na, nb, pa, pb, DA, DB); $('cmpS').hidden = $('kp').hidden = !R; if (R) { time(); prof(); corners() } models(L, T, F, pa, pb); rivals(raw, new Set(L), pa, pb); long(raw, new Set(L), pa, pb); fileList(); if (fk && document.activeElement !== fo) document.querySelector(fk)?.focus({ preventScroll: true })
}
function fixText(F0, F) {
  const a = F0.relT ? `radan lämpöön ${f(F0.T0, 0)} °C (${sg(F0.relT * 100, 2)} % / °C)` : '', b = F0.relI ? `iRatingiin ${Math.round(F0.ir0 / 100) * 100}` : '';
  if (!F) return 'Näytetään raakadata: viileä ilta ja kovat kuskit saavat mallin näyttämään nopeammalta.';
  const miss = [!F0.relT && 'lämpöä', !F0.relI && 'iRatingia'].filter(Boolean);
  return (a || b ? `Ajat ja mutkanopeudet on laskettu ${[a, b].filter(Boolean).join(' ja ')}. ` : '') + (miss.length ? `${miss.length > 1 ? 'Lämpöä ja iRatingia' : miss[0][0].toUpperCase() === 'L' ? 'Lämpöä' : 'iRatingia'} ei ole vakioitu, koska datassa ei vielä näy selvää yhteyttä aikoihin.` : '')
}
const names = (A, B) => { const j = a => a.length > 1 ? a.slice(0, -1).join(', ') + ' ja ' + a[a.length - 1] : a[0]; return [A.length ? 'nopeampi ' + j(A) : '', B.length ? 'hitaampi ' + j(B) : ''].filter(Boolean).join(', ') };
function head(no, same, la, lb, na, nb, pa, pb, DA, DB) {
  const R = V.R; if (!R) { const S = V.top; $('h').textContent = !la.length && $('grp').value && !isDemo && !$('own').options.length ? 'Luokan kuskeilla ei ole vielä kierroksia' : same && !touched.cmp && S && !$('grp').value ? `${S.n} ${S.n === 1 ? 'auto' : 'autoa'} ajanut, paras #${S.num} ${lt(S.best, 3)}` : same && !touched.cmp && $('grp').value ? `Luokassa on vasta yksi malli: ${na}` : same ? 'Valitse kaksi eri vertailtavaa' : `${!la.length ? na : nb}: ei kierroksia tällä valinnalla`; $('kp').innerHTML = ''; $('kpn').textContent = same && !touched.cmp ? 'Mallien vertailu alkaa, kun toisella mallilla on kierros. Autoja voit verrata heti: valitse Oma ja Vertaa.' : ''; return }
  const G = [], H = [], w = (x, t) => { if (x && x.sure) (x.d > 0 ? G : H).push(t) }; w(R.vmax, 'suoralla'); w(R.nopea, 'nopeissa mutkissa'); w(R.hidas, 'hitaissa mutkissa');
  $('h').textContent = `${na} vs. ${nb}: ` + (R.few ? `mitattu ero ${sg(R.lt?.d)} s, liian vähän ${V.each ? 'kierroksia' : 'kuskeja'} varmaan vertailuun` : !R.lt?.sure && !G.length && !H.length ? `ei varmaa eroa (mitattu ${sg(R.lt?.d)} s)` : [R.lt?.sure ? `${f(Math.abs(R.lt.d))} s ${R.lt.d < 0 ? 'nopeampi' : 'hitaampi'} kierros` : '', names(G, H)].filter(Boolean).join(', ') || 'ei varmaa eroa');
  const c = (x, u, t, d = 1) => `<div><b class="n${x && !x.sure ? ' un' : ''}">${x ? sg(x.d, d) + ' ' + u : '–'}</b>${t}${x && x.e != null ? ` ±${f(x.e, d)}` : ''}</div>`;
  $('kp').innerHTML = c(R.lt, 's', 'tyypillinen kierros') + c(R.vmax, 'km/h', 'huippunopeus') + (V.T.C.length ? c(R.nopea, 'km/h', 'nopeat mutkat') : '') + `<div><b class="n">${la.length} / ${lb.length}</b>kierroksia (kuskeja ${Q.uniq(la.map(l => l.d)).length} / ${Q.uniq(lb.map(l => l.d)).length})</div>`;
  $('kpn').textContent = (V.each ? 'Ero sisältää auton ja kuskin yhdessä. ' : '') + (R.few ? (V.each ? 'Varmaan eroon tarvitaan vähintään 3 kierrosta autoa kohden. ' : 'Kummallakin pitää olla vähintään 3 kuskia, jotta kuskin osuuden voi erottaa auton osuudesta. ') : `Himmeä luku = ero mahtuu ${V.each ? 'kierrosten' : 'kuskien'} väliseen vaihteluun. `) + ([DA, DB].some(D => D.some(d => d.tow)) ? 'Osa huippunopeuksista on mitattu imussa, koska vapaita kierroksia on alle 3. ' : '') + (V.T.own ? '' : 'Tällä radalla huippunopeus on 100 m keskiarvo, ja imua ei ole poistettu.')
}
/* Standings: valinnan viimeisin sessio. Treeni ja aika-ajo parhaan kierroksen mukaan, kisa ajettujen kierrosten ja maaliviivan ajan mukaan. */
function standings(pa, pb, e) {
  const raw = laps.filter(l => String(l.ses.tid) === $('trk').value && l.cls === $('cls').value && (!e || l.day === e)), z = raw[raw.length - 1]; V.top = null; if (!z) { $('sdn').textContent = ''; $('sd').innerHTML = '<tbody><tr><td>Ei kierroksia.</tr></tbody>'; return }
  const id = s => s.sub + '|' + s.sn, race = /race/i.test(z.ses.type || ''), G = {}, ky = c => c.num + '|' + (c.team || '');
  for (const l of raw) if (id(l.ses) === id(z.ses)) { const c = G[ky(l)] ||= { num: l.num, team: l.team, best: null, n: 0, te: 0 }; if (c.best == null || l.lt < c.best) c.best = l.lt; if (l.te >= c.te) { c.te = l.te; c.last = l.lt; c.car = l.car; c.d = l.d } c.n = Math.max(c.n, l.n) }
  for (const x of Object.values(files)) if (x.ses && id(x.ses) === id(z.ses)) for (const c of x.cars) if (!G[ky(c)] && (c.cls || '') === $('cls').value) G[ky(c)] = { num: c.num, best: null, n: 0, te: 0, car: (c.cs || c.car || '').trim(), team: c.team, d: c.d };
  const A = Object.values(G).sort((a, b) => race ? b.n - a.n || a.te - b.te : (a.best ?? 1e9) - (b.best ?? 1e9) || a.num - b.num), p = A[0], gap = (c, i) => !i || c.best == null ? '–' : !race ? '+' + f(c.best - p.best, 3) : c.n < p.n ? `+${p.n - c.n} krs` : '+' + f(c.te - p.te, 1);
  const ran = A.filter(c => c.best != null), b0 = ran.reduce((a, c) => !a || c.best < a.best ? c : a, null); V.top = b0 && { n: ran.length, num: b0.num, best: b0.best };
  $('sdn').textContent = `${z.ses.type || 'Sessio'} ${dd(z.day)}, ${A.length} ${A.length === 1 ? 'auto' : 'autoa'}, ${race ? 'järjestys ajettujen kierrosten mukaan' : 'järjestys parhaan kierroksen mukaan'}. Päivittyy, kun auto ylittää maaliviivan. Mukana ovat myös kierrokset, jotka iRacing on hylännyt.`;
  $('sd').innerHTML = `<thead><tr><th>Sij<th>Nro<th>Tiimi<th class="c4">Malli${ROS.length && !isDemo ? '<th class="c4 lk">Luokka' : ''}<th>Paras<th>Ero<th>Viimeisin<th>Krs</tr></thead><tbody>` + A.map((c, i) => { const k = 'c:' + c.num + '|' + (c.team || ''), t = [pa, pb].findIndex(v => v === k || v === 'm:' + c.car); return `<tr${t < 0 ? '' : ` data-s="${'ab'[t]}"`}><td>${c.best == null ? '–' : i + 1}<td>#${esc(c.num)}<td>${esc(c.team)}<span class="mo">${esc(c.car)}${klass(c.d) ? ', ' + klass(c.d).k : ''}</span><td class="c4">${esc(c.car)}${ROS.length && !isDemo ? `<td class="c4 lk">${klass(c.d)?.k || '–'}` : ''}<td>${lt(c.best, 3)}<td>${gap(c, i)}<td>${lt(c.last, 3)}<td>${c.n}</tr>` }).join('') + '</tbody>'
}
function time() {
  const { T, R, na, nb } = V, sOk = R && R.s.some(x => x); $('m0').parentNode.hidden = !T.pts; $('two').style.display = T.pts ? '' : 'block'; $('map').style.display = T.pts ? '' : 'none'; $('m1').disabled = !T.C.length; map();
  $('sn').textContent = !R ? '' : mode ? `+ = ${na} nopeampi mutkassa, − = ${nb} nopeampi (km/h).` : `− = ${na} voittaa aikaa, + = häviää. Himmeä = ei varma ero. Napauta osuutta ${T.pts ? 'kartalla tai ' : ''}listalla.`;
  if (!sOk) { $('se').innerHTML = '<p>Ei vertailtavia osuusaikoja.</p>'; return }
  const mx = Math.max(.05, ...R.s.map(x => Math.abs(x?.d || 0)));
  $('se').innerHTML = R.s.map((x, i) => x ? `<button class="bar" data-i="${i}" aria-pressed="${i === sel}"><span>${T.names[i]}</span><span class="tr"><i class="${x.sure ? '' : 'un'}" style="width:${Math.abs(x.d) / mx * 48}%;${x.d > 0 ? 'left' : 'right'}:50%;background:var(--${x.d > 0 ? 'b' : 'a'})"></i></span><span class="r">${x.sure ? '' : 'n. '}${sg(x.d, 2)} s</span></button>` : '').join('')
}
const big = () => V.T.C.map((c, i) => ({ c, x: V.R.vc[i], a: V.R.A.vc[i], b: V.R.B.vc[i] })).filter(o => o.x).sort((p, q) => q.x.sure - p.x.sure || Math.abs(q.x.d) - Math.abs(p.x.d)).slice(0, 8);
function map() {
  const { T, R, na, nb } = V, el = $('map'); if (!T.pts) { $('key').innerHTML = ''; return }
  const P = T.pts, N = P.length, xs = P.map(p => p[0]), ys = P.map(p => p[1]), x0 = Math.min(...xs) - 90, y0 = Math.min(...ys) - 60, W = Math.max(...xs) - x0 + 90, H = Math.max(...ys) - y0 + 60;
  el.setAttribute('viewBox', `${x0} ${y0} ${W} ${H}`); const px = Math.max(W / (el.clientWidth || 700), H / 600), fs = 14 * px, pl = a => 'M' + a.map(p => p.join(' ')).join('L');
  $('key').innerHTML = R ? `<span><i style="background:var(--a)"></i>${esc(na)} nopeampi</span><span><i style="background:var(--b)"></i>${esc(nb)} nopeampi</span><span class="m">${mode ? 'Isompi piste = isompi ero' : 'Paksumpi viiva = isompi ero'}, himmeä = ei varma</span>` : '';
  let g = `<path d="${pl(P)}Z" fill="none" stroke="var(--line)" stroke-width="${7 * px}" stroke-linejoin="round"/>`; const lab = [];
  if (R && !mode && R.s.some(x => x)) { const mx = Math.max(...R.s.map(x => Math.abs(x?.d || 0))) || 1; R.s.forEach((x, i) => { if (!x) return; const s = Math.round(T.B[i] * N), e = Math.round((T.B[i + 1] ?? T.B[0] + 1) * N), a = []; for (let q = s; q <= e; q++) a.push(P[q % N]);
    const w = (4 + 7 * Math.abs(x.d) / mx) * px, cl = (x.d < 0 ? 'a' : 'b') + (x.sure ? '' : 'u'); if (i === sel) g += `<path d="${pl(a)}" fill="none" stroke="var(--ink)" stroke-width="${w + 6 * px}" stroke-linejoin="round"/>`;
    g += `<path d="${pl(a)}" fill="none" stroke="var(--${cl})" stroke-width="${w}" stroke-linejoin="round"/><path class="s" data-i="${i}" d="${pl(a)}" fill="none" stroke="transparent" stroke-width="${26 * px}"/><circle cx="${a[0][0]}" cy="${a[0][1]}" r="${2.5 * px}" fill="var(--bg)" pointer-events="none"/>`; if (x.sure || i === sel) lab.push([a[a.length >> 1], i === sel ? T.names[i] + ' ' + (x.sure ? '' : 'n. ') + sg(x.d, 2) : sg(x.d, 2)]) }) }
  if (R && mode) { const mx = Math.max(.1, ...R.vc.map(x => Math.abs(x?.d || 0))); T.C.forEach((c, i) => { const x = R.vc[i], q = P[Math.round(c.p * N) % N]; if (x) g += `<circle cx="${q[0]}" cy="${q[1]}" r="${(3 + 7 * Math.abs(x.d) / mx) * px}" fill="var(--${(x.d > 0 ? 'a' : 'b') + (x.sure ? '' : 'u')})" stroke="var(--bg)" stroke-width="${1.5 * px}"><title>T${c.n} ${sg(x.d)} km/h</title></circle>` }); for (const o of big()) if (o.x.sure) lab.push([P[Math.round(o.c.p * N) % N], `T${o.c.n} ${sg(o.x.d)}`]) }
  g += `<circle cx="${P[0][0]}" cy="${P[0][1]}" r="${4 * px}" fill="var(--ink)"><title>Maaliviiva</title></circle>`;
  const bx = []; for (const [q, t] of lab) { const w = t.length * fs * .56, h = fs * 1.15; let best; for (const r of [20, 30, 42, 56]) for (let k = 0; k < 16; k++) { const an = k * Math.PI / 8, cx = q[0] + Math.cos(an) * (r * px * .6 + w / 2), cy = q[1] + Math.sin(an) * (r * px * .6 + h / 2), b = [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2];
    let c = r * .05; if (b[0] < x0 || b[2] > x0 + W || b[1] < y0 || b[3] > y0 + H) c += 99; for (const o of bx) if (b[0] < o[2] && b[2] > o[0] && b[1] < o[3] && b[3] > o[1]) c += 30; for (let j = 0; j < N; j += 2) { const p = P[j]; if (p[0] > b[0] - 5 * px && p[0] < b[2] + 5 * px && p[1] > b[1] - 4 * px && p[1] < b[3] + 4 * px) c++ } if (!best || c < best.c) best = { c, cx, cy, b } }
    bx.push(best.b); g += `<text x="${best.cx}" y="${best.cy + fs * .35}" text-anchor="middle" fill="var(--ink)" style="font-size:${fs}px;stroke-width:${3 * px}px" pointer-events="none">${t}</text>` }
  el.innerHTML = g
}
function prof() {
  const { T, PA, PB, na, nb } = V, s = $('pr'), ok = PA && PB && PA.length === PB.length; s.style.display = ok ? '' : 'none'; s.classList.toggle('un', !!ok && V.R.few); $('prn').textContent = ok ? (V.R.few ? 'Ei varma, dataa on liian vähän. ' : '') + `Ylöspäin (oranssi) = ${na} nopeampi, alaspäin (sininen) = ${nb} nopeampi. km/h, kolmen 100 m pätkän keskiarvo. Jos ero kasvaa heti mutkan jälkeen, se syntyy ulostulosta.` : 'Ei vertailtavaa dataa.'; if (!ok) return;
  const d0 = PA.map((v, i) => v == null || PB[i] == null ? null : v - PB[i]), n = d0.length, d = d0.map((_, i) => { const a = [d0[(i + n - 1) % n], d0[i], d0[(i + 1) % n]].filter(v => v != null); return a.length ? a.reduce((x, y) => x + y, 0) / a.length : null });
  const w = s.clientWidth, h = s.clientHeight, mx = Math.max(2, ...d.map(v => Math.abs(v || 0))), X = i => 44 + i / n * (w - 50), Y = v => 10 + (1 - (v + mx) / (2 * mx)) * (h - 44), st = Math.max(1, Math.round(mx / 2)); let g = '';
  for (const v of [-st, 0, st]) g += `<path d="M40 ${Y(v)}H${w - 6}" stroke="var(--${v ? 'line' : 'mut'})"/><text x="36" y="${Y(v) + 5}" text-anchor="end" fill="var(--mut)">${v ? sg(v, 0) : 0}</text>`;
  d.forEach((v, i) => { if (v == null) return; const y = Y(Math.max(v, 0)), k = Math.abs(Y(v) - Y(0)); g += `<rect x="${X(i).toFixed(1)}" y="${y.toFixed(1)}" width="${Math.max(1, (w - 50) / n - .4).toFixed(2)}" height="${Math.max(.5, k).toFixed(1)}" fill="var(--${v > 0 ? 'a' : 'b'})"><title>${f(i * T.mini / 1000)} km: ${sg(v)} km/h</title></rect>` });
  let lx = -99; const mark = T.C.length ? T.C.map(c => [c.p, 'T' + c.n]) : Array.from({ length: 6 }, (_, i) => [i / 6, f(i / 6 * T.tl / 1000) + ' km']); for (const [p, t] of mark) { const x = X(p * n); if (x - lx < 34) continue; lx = x; g += `<text x="${x}" y="${h - 8}" text-anchor="middle" fill="var(--mut)">${t}</text>` } s.innerHTML = g
}
function corners() { const { T, R, na, nb } = V; $('cS').hidden = !T.C.length; if (!T.C.length) return; const B = R ? big() : []; $('ct').innerHTML = !B.length ? '<tbody><tr><td>Ei vertailtavaa dataa.</tr></tbody>' : `<thead><tr><th>Mutka<th>Tyyppi<th>${esc(na)}<th>${esc(nb)}<th>Ero</tr></thead><tbody>` + B.map(o => `<tr><td>T${o.c.n}<td>${o.c.t}<td>${f(o.a)}<td>${f(o.b)}<td>${o.x.sure ? '' : 'n. '}${sg(o.x.d)}</tr>`).join('') + '</tbody>' }
function models(L, T, F, pa, pb) {
  const M = Q.uniq(L.map(l => l.car)).map(c => { const l = L.filter(x => x.car === c), D = Q.drivers(l, T, F), ir = D.map(d => d.ir).filter(Boolean), nd = Q.uniq(l.map(x => x.d)).length; return { c, n: l.length, nd, ...Q.point(D, T), e: Q.margin(D), ir: ir.length ? ir.reduce((a, b) => a + b, 0) / ir.length : null, wk: l.length < 20 || nd < 3 } }).sort((a, b) => a.lt - b.lt), hasC = T.C.length > 0, tag = c => 'm:' + c === pa ? ' data-s="a"' : 'm:' + c === pb ? ' data-s="b"' : '';
  $('mt').innerHTML = `<thead><tr><th>Malli<th>Vauhti<th>±<th>Vmax${hasC ? '<th>Nopeat<th>Keskin.<th>Hitaat' : ''}<th>Krs<th>Kuskit<th>iRating ka</tr></thead><tbody>` + M.map(m => `<tr${tag(m.c)}><td>${esc(m.c)}${m.wk ? ' ⚠' : ''}<td>${lt(m.lt)}<td>${m.e == null ? '–' : f(m.e) + ' s'}<td>${f(m.vmax)}${hasC ? `<td>${f(m.nopea)}<td>${f(m.keski)}<td>${f(m.hidas)}` : ''}<td>${m.n}<td>${m.nd}<td>${m.ir ? Math.round(m.ir) : '–'}</tr>`).join('') + '</tbody>';
  const P = M.filter(m => m.vmax != null && m.nopea != null); $('scS').hidden = P.length < 2; if (P.length < 2) return;
  const s = $('sc'), w = s.clientWidth, h = s.clientHeight, rg = k => { const a = P.map(m => m[k]), lo = Math.min(...a), hi = Math.max(...a), p = Math.max(.5, (hi - lo) * .12); return [lo - p, hi + p] }, [xa, xb] = rg('vmax'), [ya, yb] = rg('nopea'), X = x => 50 + (x - xa) / (xb - xa) * (w - 70), Y = y => h - 44 - (y - ya) / (yb - ya) * (h - 64);
  const tk = (a, b) => { const st = [.5, 1, 2, 5, 10, 20].find(q => (b - a) / q <= 5) || 50, o = []; for (let v = Math.ceil(a / st) * st; v <= b; v += st) o.push(v); return o }; let g = '';
  for (const t of tk(xa, xb)) g += `<path d="M${X(t)} 12V${h - 40}" stroke="var(--line)"/><text x="${X(t)}" y="${h - 22}" fill="var(--mut)" text-anchor="middle">${f(t, t % 1 ? 1 : 0)}</text>`; for (const t of tk(ya, yb)) g += `<path d="M46 ${Y(t)}H${w - 12}" stroke="var(--line)"/><text x="38" y="${Y(t) + 5}" fill="var(--mut)" text-anchor="end">${f(t, t % 1 ? 1 : 0)}</text>`;
  g += `<text x="${w - 12}" y="${h - 3}" fill="var(--mut)" text-anchor="end">Vmax km/h</text><text x="50" y="${h - 3}" fill="var(--mut)">↑ nopeat mutkat km/h</text>`; const bx = P.map(m => [X(m.vmax) - 9, Y(m.nopea) - 9, X(m.vmax) + 9, Y(m.nopea) + 9]);
  for (const m of P) { const o = 'm:' + m.c === pa, c = 'm:' + m.c === pb, x = X(m.vmax), y = Y(m.nopea), W = m.c.length * 7.4; let best; for (const [ax, dx, dy] of [['start', 13, 5], ['end', -13, 5], ['middle', 0, -14], ['middle', 0, 24], ['start', 11, -9], ['end', -11, -9], ['start', 11, 19], ['end', -11, 19]]) { const l = x + dx - (ax === 'end' ? W : ax === 'middle' ? W / 2 : 0), b = [l, y + dy - 13, l + W, y + dy + 3]; let q = (b[0] < 48 || b[2] > w ? 50 : 0) + (b[1] < 0 || b[3] > h - 38 ? 50 : 0); for (const z of bx) if (b[0] < z[2] && b[2] > z[0] && b[1] < z[3] && b[3] > z[1]) q += 10; if (!best || q < best.q) best = { q, ax, dx, dy, b } } bx.push(best.b);
    g += `<circle cx="${x}" cy="${y}" r="${o || c ? 9 : 6}" fill="var(--${o ? 'a' : c ? 'b' : 'mut'})"/><text x="${x + best.dx}" y="${y + best.dy}" text-anchor="${best.ax}" fill="var(--${o ? 'a' : c ? 'b' : 'ink'})">${esc(m.c)}</text>` } s.innerHTML = g
}
function rivals(raw, ok, pa, pb) {
  const A = Q.rivals(raw, ok); $('rt').innerHTML = !A.length ? '<tbody><tr><td>Ei vielä kierroksia.</tr></tbody>' : `<thead><tr><th>Nro<th>Tiimi<th class="c4">Malli${ROS.length && !isDemo ? '<th class="c4 lk">Luokka' : ''}<th>Tyypillinen<th>Paras<th>Keskiarvo<th>Hajonta<th>Krs<th>Yli 107 %</tr></thead><tbody>` + A.map(s => { const c = 'm:' + s.car === pa || 'c:' + s.k === pa ? 'a' : 'm:' + s.car === pb || 'c:' + s.k === pb ? 'b' : null; return `<tr data-k="${esc(s.k)}" tabindex="0"${c ? ` data-s="${c}"` : ''}><td>#${esc(s.num)}<td>${esc(s.team)}${s.d.length > 1 ? ` (${s.d.length} kuskia)` : ''}${sub(s.d[0])}<span class="mo">${esc(s.car)}${klass(s.d[0]) ? ', ' + klass(s.d[0]).k : ''}</span><td class="c4">${esc(s.car)}${ROS.length && !isDemo ? `<td class="c4 lk">${klass(s.d[0])?.k || '–'}` : ''}<td>${lt(s.typ)}<td>${lt(s.best)}<td>${lt(s.avg)}<td>${s.iqr == null ? '–' : f(s.iqr) + ' s'}<td>${s.n}<td>${s.slow}</tr>` }).join('') + '</tbody>'
}
function long(raw, ok, pa, pb) {
  const S = {}; for (const s of Q.stints(raw, ok)) { const k = s.num + '|' + s.team; if (!S[k] || s.n > S[k].n || s.n === S[k].n && s.pace < S[k].pace) S[k] = { ...s, k } }
  LINES = Object.values(S).sort((a, b) => (b.n >= 4) - (a.n >= 4) || a.pace - b.pace); if (!shown || !LINES.some(s => shown.has(s.k))) shown = new Set(LINES.slice(0, 5).map(s => s.k));
  const col = s => 'm:' + s.car === pa || 'c:' + s.k === pa ? 'a' : 'm:' + s.car === pb || 'c:' + s.k === pb ? 'b' : null;
  $('tt').innerHTML = !LINES.length ? `<tbody><tr><td>Ei vielä kahta täyttä kierrosta peräkkäin${$('grp').value && !isDemo ? ` luokassa ${$('grp').selectedOptions[0].textContent}` : ''}.</tr></tbody>` : '<thead><tr><th>Nro<th>Tiimi<th>Malli<th>Krs<th>Vauhti<th>Pudotus</tr></thead><tbody>' + LINES.map(s => `<tr data-k="${esc(s.k)}" tabindex="0" class="${shown.has(s.k) ? 'on' : ''}"${col(s) ? ` data-s="${col(s)}"` : ''}><td>#${esc(s.num)}<td>${esc(s.team)}<td>${esc(s.car)}<td>${s.n}<td>${lt(s.pace)}<td>${s.drop == null ? '–' : `${sg(s.drop)} ±${f(s.dropE)} s`}</tr>`).join('') + '</tbody>';
  const Z = LINES.filter(s => shown.has(s.k)), el = $('st'); el.style.display = Z.length ? '' : 'none'; if (!Z.length) return;
  const w = el.clientWidth, h = el.clientHeight, all = Z.flatMap(s => s.l.map(x => x.lt)); let lo = Math.floor(Math.min(...all)), hi = Math.ceil(Math.max(...all)); const st = [1, 2, 5, 10, 20].find(q => (hi - lo) / q <= 7) || 30; lo = Math.floor(lo / st) * st; hi = Math.ceil(hi / st) * st;
  const n = Math.max(...Z.map(s => s.l[s.l.length - 1].n - s.l[0].n + 1)), X = q => 52 + q / Math.max(1, n - 1) * (w - 52 - 70), Y = v => 14 + (hi - v) / (hi - lo) * (h - 58); let g = '';
  for (let v = lo; v <= hi; v += st) g += `<path d="M46 ${Y(v)}H${w - 70}" stroke="var(--line)"/><text x="40" y="${Y(v) + 5}" text-anchor="end" fill="var(--mut)">${lt(v, 0)}</text>`; const q = Math.ceil(n / 12); for (let i = 0; i < n; i += q) g += `<text x="${X(i)}" y="${h - 22}" text-anchor="middle" fill="var(--mut)">${i + 1}</text>`; g += `<text x="${X(n - 1)}" y="${h - 3}" text-anchor="end" fill="var(--mut)">Ajon kierros</text>`;
  const E = Z.map(s => ({ s, y: Y(s.l[s.l.length - 1].lt), x: X(s.l[s.l.length - 1].n - s.l[0].n) })).sort((a, b) => a.y - b.y); E.forEach((e, i) => e.t = i ? Math.max(e.y, E[i - 1].t + 17) : Math.max(16, e.y)); const ov = E[E.length - 1].t - (h - 44); if (ov > 0) { E[E.length - 1].t -= ov; for (let i = E.length - 2; i >= 0; i--) E[i].t = Math.min(E[i].t, E[i + 1].t - 17) }
  for (const e of E) { const c = col(e.s); g += `<path d="M${e.s.l.map(x => X(x.n - e.s.l[0].n) + ' ' + Y(x.lt)).join('L')}" fill="none" stroke="var(--${c || 'mut'})" stroke-width="${c ? 3 : 1.5}"/><path d="M${e.x + 4} ${e.y}L${w - 62} ${e.t}" stroke="var(--line)"/><text x="${w - 58}" y="${e.t + 5}" fill="var(--${c || 'ink'})">#${esc(e.s.num)}</text>` } el.innerHTML = g
}
function fileList() { $('files').innerHTML = Object.entries(files).map(([n, x]) => `<div class="fl"><span>${esc(n)}<br><span class="m">${x.laps.length} kierrosta</span></span>${isDemo ? '' : `<button class="btn" data-del="${esc(n)}">Poista</button>`}</div>`).join('') }
function csv() {
  const T = V.T, s = x => { x = String(x ?? ''); if (/^[=+\-@]/.test(x)) x = "'" + x; return /[;"\n]/.test(x) ? '"' + x.replace(/"/g, '""') + '"' : x }, n = (x, d = 3) => x == null ? '' : x.toFixed(d).replace('.', ',');
  const R = [['Ilta', 'Klo', 'Nro', 'Tiimi', 'Malli', 'Kuski', 'RT24h-luokka', 'RT24h-tiimi', 'iRating', 'Kierros', 'Stintin kierros', 'Pitti', 'Aika s', 'Vmax', 'Imussa', 'Rata °C', 'TrackWetness', ...T.names, ...T.C.map(c => 'T' + c.n + ' km/h')].join(';')];
  for (const l of laps.filter(l => String(l.ses.tid) === $('trk').value)) { const g = Q.segs(l, T) || []; R.push([l.day, hm(l._t), s(l.num), s(l.team), s(l.car), s(l.d), klass(l.d)?.k || '', s(klass(l.d)?.t || ''), l.ir || '', l.n, l.sl, l.pit ? 1 : 0, n(l.lt), n(l.vx ? Math.max(...l.vx.filter(v => v != null)) : null, 1), l.tow ? 1 : 0, n(l.tt, 1), l.wet ?? '', ...T.names.map((_, i) => n(g[i])), ...T.C.map(c => n(l.vc?.['t' + c.n], 1))].join(';')) }
  const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob(['\ufeff' + R.join('\r\n')], { type: 'text/csv' })); a.download = isDemo ? 'spekkaus_esimerkki.csv' : 'spekkaus.csv'; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000)
}

/* ---------- tapahtumat ---------- */
document.addEventListener('click', async e => {
  const b = e.target.closest('[data-do],[data-del]'); if (!b) return; say('');
  if (b.dataset.do === 'dir') pickDir(); if (b.dataset.do === 'file') $('fi').click(); if (b.dataset.do === 'demo') demo();
  if (b.dataset.del) { const n = b.dataset.del; delete files[n]; gone.add(n); await idb('files', 'readwrite', s => s.delete(n)); await keepGone(); tabs?.postMessage({ del: n }); refresh() }
});
$('fi').onchange = async () => { const l = [...$('fi').files]; $('fi').value = ''; if (l.length) { say(''); await add(l) } };
let armed = 0; $('clr').onclick = async () => { if (!isDemo && Date.now() - armed > 4000) { armed = Date.now(); $('clr').textContent = 'Paina uudelleen: poistaa selaimen datan'; setTimeout(() => $('clr').textContent = 'Tyhjennä kaikki', 4000); return } armed = 0; $('clr').textContent = 'Tyhjennä kaikki'; const was = isDemo; dir = null; clearInterval(timer); files = {}; isDemo = false; touched = {}; if (!was) { await wipe(); tabs?.postMessage({ clear: 1 }) } else await load(); refresh() };
const wipe = async () => { gone.clear(); saved = false; await idb('files', 'readwrite', s => s.clear()); await idb('meta', 'readwrite', s => s.clear()) };
const tabs = window.BroadcastChannel ? new BroadcastChannel('spek') : null; if (tabs) tabs.onmessage = async ({ data: m }) => { if (isDemo) return; if (m.clear) { dir = null; clearInterval(timer); files = {}; await wipe() } if (m.del) { gone.add(m.del); delete files[m.del] } refresh() };
$('csv').onclick = csv;
for (const ev of ['dragover', 'dragleave', 'drop']) document.addEventListener(ev, e => { e.preventDefault(); document.body.classList.toggle('over', ev === 'dragover'); if (ev === 'drop' && e.dataTransfer.files.length) { say(''); add([...e.dataTransfer.files]) } });
for (const i of ['own', 'cmp']) $(i).onchange = () => { touched[i] = 1; if (!isDemo) pref(i, $(i).value); draw() };
$('grp').onchange = () => { pref('grp', $('grp').value); shown = null; fill(); draw() };
$('rosS').onclick = () => { const t = $('rosT').value, n = Q.roster(t); if (t.trim() && !n.length) { $('rosM').textContent = 'Listasta ei löytynyt kuskeja. Tarkista muoto.'; return } useRos(t); pref('lista', $('rosT').value); $('rosM').textContent = `Tallennettu: ${n.length} kuskia.`; if (laps.length) { fill(); draw() } };
for (const i of ['eve', 'wet', 'fix']) $(i).onchange = () => { touched[i] = 1; draw() }; for (const i of ['trk', 'cls']) $(i).onchange = () => { touched[i] = 1; if (i === 'trk') delete touched.eve; sel = -1; shown = null; fill(); draw() };
const press = () => { for (const i of [0, 1]) $('m' + i).setAttribute('aria-pressed', mode === i) };
$('map').onclick = $('se').onclick = e => { const t = e.target.closest('[data-i]'); if (!t) return; sel = sel === +t.dataset.i ? -1 : +t.dataset.i; const bar = t.matches('.bar'); mode = 0; press(); time(); if (bar) $('se').querySelector(`[data-i="${t.dataset.i}"]`)?.focus({ preventScroll: true }) };
for (const i of [0, 1]) $('m' + i).onclick = () => { mode = i; press(); time() };
const row = e => { const t = e.target.closest('tr[data-k]'); if (!t || e.type === 'keydown' && e.key !== 'Enter' && e.key !== ' ') return; e.preventDefault(); shown.has(t.dataset.k) ? shown.delete(t.dataset.k) : shown.add(t.dataset.k); draw(); $('tt').querySelector(`tr[data-k="${CSS.escape(t.dataset.k)}"]`)?.focus({ preventScroll: true }) }; $('tt').onclick = $('tt').onkeydown = row;
$('rt').onclick = $('rt').onkeydown = e => { const t = e.target.closest('tr[data-k]'); if (!t || e.type === 'keydown' && e.key !== 'Enter' && e.key !== ' ') return; e.preventDefault(); $('cmp').value = 'c:' + t.dataset.k; $('cmp').onchange(); if (e.type === 'click') $('h').scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion:reduce)').matches ? 'auto' : 'smooth' }) };
let lw = 0; new ResizeObserver(() => { const w = $('app').clientWidth; if (w && w !== lw) { lw = w; draw() } }).observe($('app'));
async function load() { const K = await idb('files', 'readonly', s => s.getAllKeys()), X = await idb('files', 'readonly', s => s.getAll()); (K || []).forEach((k, i) => put(k, X[i])) }
useRos(pref('lista')); $('grp').value = pref('grp') || ''; if ($('grp').selectedIndex < 0 || !ROS.length) $('grp').value = '';
load().then(async () => { if (!window.showDirectoryPicker) $('nodir').hidden = false; gone = new Set(await idb('meta', 'readonly', s => s.get('gone')) || []); const h = await idb('meta', 'readonly', s => s.get('dir')); saved = !!h; await refresh(); if (h?.queryPermission && await h.queryPermission({ mode: 'read' }) === 'granted') follow(h) });
}
